# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's evaluated geometry kept between Modo's sessions, mesh by mesh (the Scene cache, cache_folder).

A whole reading of Modo's render cache (evaluated.capture) is most of a cold start's wait: on a tester's car, 45 s of
46 after one mesh had been moved a millimetre, as an unsaved scene is never taken from the scene-read cache
(scene_reading). Yet every one of its 345 meshes made its surfaces from itself alone. So the last reading is kept on
disk with a fingerprint of each mesh it read (its points, polygons, tags and maps, by the geometry adapter's
MR_mesh_digest, and its own channels), and a cold start reads again only the surfaces of meshes whose fingerprint
changed, or that are not plain meshes (instanced from other scenes, generated, deformed, streamed); the others are
taken from the kept reading (evaluated.capture's only/before, the adapter's MR_geometry_snapshot_some), with each
surface's place and visibility listed anew. Where nothing changed (no mesh's fingerprint, no surface's item's place or
channels, nor the Shader Tree: standing), Modo's render cache is not made at all, and the kept surfaces are taken
whole: making it was a cold start's 8 s on a tester's car even with every mesh kept.

What else makes surfaces is in the key the reading is kept under: the scene file's path, whether Modo
displaced them (and then every Shader Tree layer's channels and the images they name, as Modo's displacement reads
them), the render item's channels, Modo's version, the adapter and the kit's reading code. Not the moment: a plain
mesh's fingerprint is taken at the moment read, and what is not a plain mesh is read again every time, so one kept
reading serves every frame of an animation; it is written again only where a plain mesh changed."""
import codecs
import hashlib
import os
import pickle
import threading


def _system_code_page(error):
    """A codecs error handler: bytes that are not UTF-8 read in Windows' own code page, as Modo gave them."""
    raw = error.object
    end = error.end
    # The run of bytes past ASCII the bad one is in: a character of a two-byte code page (Japanese, Chinese) takes two.
    while end < len(raw) and raw[end] >= 0x80:
        end += 1
    for name in ('mbcs', 'cp1252'):
        try:
            return raw[error.start:end].decode(name), end
        except (LookupError, UnicodeDecodeError):
            continue
    return raw[error.start:end].decode('latin-1'), end


codecs.register_error('moonray-system-code-page', _system_code_page)


def adapter_text(raw):
    """Text the geometry adapter wrote (MR_geometry_snapshot_*'s JSON, MR_surfaces_bypass's names): UTF-8, but a polygon
    tag, as Modo's render cache gives it (MaterialPTag, PartPTag), is in Windows' own code page. A tester's scene,
    2026-12-13: a material tag 'SteckerSchwarz_Glänzend' came as 0xE4 for its 'ä', and the reading failed
    (UnicodeDecodeError), or, read with replacements, matched no material of the Shader Tree."""
    return raw.decode('utf-8', errors='moonray-system-code-page')


# The form of what is kept: one kept in another is not taken.
FORM = 2
KIND = 'Geometry'
# What a cold start did, for probes: 'kept' readings taken, meshes read again, why one was not taken.
LAST = {}


def _bridge():
    try:
        from . import evaluated
        bridge = evaluated._load()
        call = bridge.MR_mesh_digest
    except (AttributeError, ValueError, OSError):
        return None
    import ctypes
    call.argtypes = [ctypes.c_void_p]
    call.restype = ctypes.c_char_p
    return call


def _digests(call, meshes):
    """The adapter's digest of each mesh, in order (None where it has none), and what its polygons are, six numbers a mesh
    (plain faces of three corners, of four, of more, subdivision surfaces, faces of fewer than three corners, anything else)
    or None: all in one call, several meshes at a time each by one of the machine's threads (MR_mesh_digests); by an older
    adapter one after another, which took 15 to 22 s over a car's 213 meshes."""
    import ctypes
    from . import evaluated
    addresses = [mesh.__peekobj__() for mesh in meshes]
    try:
        many = evaluated._load().MR_mesh_digests
    except (AttributeError, ValueError, OSError):
        many = None
    if many is not None and addresses:
        many.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_int, ctypes.c_char_p, ctypes.POINTER(ctypes.c_int), ctypes.c_int]
        many.restype = ctypes.c_int
        count = len(addresses)
        words, kinds = ctypes.create_string_buffer(33 * count), (ctypes.c_int * (6 * count))()
        if many((ctypes.c_void_p * count)(*addresses), count, words, kinds, 0) == 0:
            held = words.raw
            return [(held[33 * i:33 * i + 32], tuple(kinds[6 * i:6 * i + 6])) if held[33 * i] else (None, None) for i in range(count)]
    found = []
    for address in addresses:
        held = call(address)
        found.append((held if held and not held.startswith(b'!') else None, None))
    return found


def _channels(digest, item, read):
    """The item's own channels' values into digest: numbers and text, not objects (its mesh, its matrices)."""
    import lx
    integer, number, text = lx.symbol.i_TYPE_INTEGER, lx.symbol.i_TYPE_FLOAT, lx.symbol.i_TYPE_STRING
    for index in range(item.ChannelCount()):
        try:
            kind = item.ChannelType(index)
            if kind == integer:
                value = read.Integer(item, index)
            elif kind == number:
                value = round(read.Double(item, index), 9)
            elif kind == text:
                value = read.String(item, index)
            else:
                continue
        except (LookupError, RuntimeError, TypeError, ValueError):
            continue
        digest.update(('%d=%r;' % (index, value)).encode('utf-8', errors='replace'))


def _smoothing(scene, read):
    """Every material's Smoothing and Smoothing Angle at the moment read: Modo's render cache smooths a mesh's normals
    by the angle of the material it wears, which no channel of the mesh holds. Left out of the fingerprint, a material's
    Smoothing Angle edited (or keyed: the geometry soak, 2026-11-30, 10 degrees then 90) kept the normals read before,
    faceted, until the mesh itself was edited."""
    import lx
    parts = []
    for material in sorted(scene.items('advancedMaterial'), key=lambda m: m.id):
        raw = lx.object.Item(material)
        values = []
        for name in ('smooth', 'smAngle'):
            try:
                values.append(round(read.Double(raw, raw.ChannelLookup(name)), 9))
            except (LookupError, RuntimeError, TypeError, ValueError, AttributeError):
                values.append(None)
        parts.append('%s=%r' % (material.id, values))
    return hashlib.blake2b(';'.join(parts).encode('utf-8', errors='replace'), digest_size=16).hexdigest()


def fingerprints(time, identities=None, watched=None):
    """Each plain mesh's fingerprint by its identity: the adapter's digest of its evaluated mesh, with its own
    channels'. None where the adapter has no digest (older than this kit). watched: what is held in memory for the
    open scene (session): a mesh no edit was heard of since its fingerprint was taken (Edits), at the same moment, keeps
    it, without its points and polygons read again; the others are read."""
    call = _bridge()
    if call is None:
        return None
    import lx
    import modo
    scene = modo.Scene()
    read = lx.object.Scene(scene).Channels(None, float(time))
    from .incremental import deformed_meshes, own_geometry
    bent = deformed_meshes(scene)
    if bent is None:
        return None
    earlier = {}
    smoothing = _smoothing(scene, read)
    if watched is not None and watched.get('smoothing') == smoothing:
        heard = _EDITS.heard(watched)
        # Only where nothing else makes a mesh's geometry (no mesh operations, no kind of item not known to make none)
        # does an edit of the mesh's item say all there is to know.
        if heard is not None and watched.get('time') == float(time) and watched.get('moment') == _moment(time) and own_geometry(scene):
            earlier = {identity: value for identity, value in (watched.get('prints') or {}).items() if identity not in heard}
    found = {}
    from time import perf_counter as clock
    waiting = []
    kept = 0
    began = clock()
    for item in scene.items('mesh', superType=False):
        if identities is not None and item.id not in identities:
            continue
        if item.id in bent:
            continue
        if item.id in earlier:
            found[item.id] = earlier[item.id]
            kept += 1
            continue
        raw = lx.object.Item(item)
        try:
            # The evaluated mesh channel holds a mesh filter, which makes the mesh (as Modo's MeshProvider does).
            mesh = modo.meshgeometry.MeshProvider.meshFromMeshChannel(raw, 'deformed', float(time))
            mesh.__peekobj__()
        except (LookupError, RuntimeError, TypeError, ValueError, AttributeError):
            continue
        waiting.append((item.id, raw, mesh))
    made = clock()
    from . import mesh_reader
    for (identity, raw, mesh), (held, kinds) in zip(waiting, _digests(call, [mesh for _, _, mesh in waiting])):
        if kinds is not None:
            # Curves and loose points are looked for later in the meshes that have any alone (extra_geometry.collect).
            mesh_reader.SURFACES_ONLY[identity] = (mesh.PolygonCount(), mesh.PointCount()) if not (kinds[4] or kinds[5]) else None
        if held is None:
            continue
        digest = hashlib.blake2b(held, digest_size=16)
        _channels(digest, raw, read)
        digest.update(smoothing.encode('ascii'))
        found[identity] = digest.hexdigest()
    LAST['meshes_made_seconds'], LAST['digests_seconds'] = round(made - began, 3), round(clock() - made, 3)
    LAST['digests_kept'] = kept
    if watched is not None and identities is None:
        watched['prints'], watched['time'], watched['smoothing'] = dict(found), float(time), smoothing
        # And when the render cache places the surfaces then (evaluated.shutter_open), which the render camera's shutter moves.
        watched['moment'] = _moment(time)
    return found


# ---- Held in memory while the scene is open ----
# The last reading of each open scene (by scene_watch's key), with its fingerprints, held in RAM: a preview started
# again reads neither the kept reading from disk (812 MB, 1 s on a tester's car) nor, for the meshes no edit was heard
# of (Edits), their points and polygons for their fingerprints (6 s). Let go when the scene closes (scene_watch); never
# written anywhere.
_SESSION = {}


class _Heard:
    """What Modo told of since each scene's fingerprints were taken: the items edited (a channel's value, added,
    removed, put under another, tagged), or that anything may have changed (anything else it tells of). Its listener
    (lxifc.SceneItemListener, one COM object kept, as changes.Changes) is added with the first scene held."""

    def __init__(self):
        self.listener = None

    def start(self):
        if self.listener is not None:
            return
        import lx
        import lxifc
        heard = self

        class Listener(lxifc.SceneItemListener):
            def _item(self, item, *args):
                try:
                    heard.mark(lx.object.Item(item).Ident())
                except (RuntimeError, LookupError, TypeError):
                    heard.mark(None)

            def _any(self, *args):
                heard.mark(None)

            def sil_ChannelValue(self, action, item, index):
                self._item(item)
            sil_ItemAdd = sil_ItemRemove = sil_ItemParent = sil_ItemChild = sil_ItemTag = _item
            sil_ItemPostDelete = sil_SceneClear = sil_ItemAddChannel = sil_ItemRemoveChannel = _any
            sil_ItemLocal = sil_ItemSource = sil_ItemPackage = _any
        made = Listener()
        try:
            # Taken out as Modo quits, while Python still stands (quit_release).
            from . import quit_release
            com = quit_release.listen(made)
        except (RuntimeError, LookupError):
            return
        self.listener = (made, com)

    def mark(self, identity):
        for held in _SESSION.values():
            if identity is None:
                held['everything'] = True
            else:
                held['edited'].add(identity)

    def quiet(self, held):
        """Whether nothing at all was told of since held's fingerprints were taken (and something was listening)."""
        return self.listener is not None and not held.get('everything', True) and not held.get('edited')

    def heard(self, held):
        """The items edited since held's fingerprints were taken, cleared for the next; None where anything may have
        changed, or nothing was listening."""
        if self.listener is None:
            return None
        everything, edited = held.get('everything', True), set(held.get('edited') or ())
        held['everything'], held['edited'] = False, set()
        return None if everything else edited


_EDITS = _Heard()


def session(displaced=True):
    """What is held in memory for the open scene: {'key', 'held' (fingerprints, reading, standing) or None, 'prints',
    'time', 'edited', 'everything'}; made the first time, and let go when the scene closes. A reading displaced by Modo
    and one undisplaced each have their own: the estimate of Modo's displaced cut (host.modo_cut_refused) reads the scene
    undisplaced before every displaced reading of a new frame, and held in one place the two took turns, so that each
    frame's displaced reading came from disk, made anew (2.7 s a frame of a plane's 1.3 M triangles, for 0.03 s)."""
    return _slot(None if displaced else 'undisplaced')


def estimate_session():
    """What the estimate of Modo's displaced cut keeps for the open scene (host.modo_cut_refused): as session(), with
    the items edited since it last looked (_EDITS.heard), and its 'sample'."""
    return _slot('estimate')


# The slots held for each open scene beside its displaced reading's (session): and its Mesh Lights' prototype shapes
# (host.mesh_light_shape), kept while nothing is heard of their meshes.
_SLOTS = ('undisplaced', 'estimate', 'mesh-lights')


def _slot(name):
    import modo
    from . import scene_watch
    scene_key = scene_watch.key(modo.Scene())
    if scene_key is None:
        return None
    slot = scene_key if name is None else (name, scene_key)
    if slot not in _SESSION:
        scene_watch.watch(_closed)
        _SESSION[slot] = {'key': None, 'held': None, 'prints': None, 'time': None, 'edited': set(), 'everything': True}
        _EDITS.start()
    return _SESSION[slot]


def _closed(scene_key):
    """A scene closed: what was held in memory for it let go (every scene's where it cannot be told which)."""
    if scene_key is None:
        _SESSION.clear()
    else:
        _SESSION.pop(scene_key, None)
        for name in _SLOTS:
            _SESSION.pop((name, scene_key), None)


def _settings(time, displaced):
    """What, beside the meshes, makes the surfaces Modo's render cache gives: as a digest."""
    import lx
    import modo
    scene = modo.Scene()
    read = lx.object.Scene(scene).Channels(None, float(time))
    digest = hashlib.blake2b(digest_size=16)
    digest.update(b'displaced' if displaced else b'plain')
    _channels(digest, lx.object.Item(scene.renderItem), read)
    if displaced:
        # Modo displaces by the Shader Tree's textures: every layer's channels, and the images they name as they stand.
        layer = lx.service.Scene().ItemTypeLookup('textureLayer')
        for item in scene.iterItems():
            if not item.TestType(layer) and item.type != 'videoStill':
                continue
            digest.update(item.id.encode('utf-8'))
            _channels(digest, lx.object.Item(item), read)
            if item.type == 'videoStill':
                try:
                    path = str(item.channel('filename').get() or '')
                    stat = os.stat(path)
                    digest.update(('%s:%d:%d' % (path, stat.st_size, stat.st_mtime_ns)).encode('utf-8', errors='replace'))
                except (OSError, AttributeError, LookupError, RuntimeError, TypeError):
                    digest.update(b'-')
    return digest.hexdigest()


def _moment(time):
    """When Modo's render cache places the surfaces it gives for the scene at time (evaluated.shutter_open)."""
    from .evaluated import shutter_open
    return round(shutter_open(time), 9)


def key(time, displaced):
    """What the scene's evaluated geometry is kept under, or None where it is not to be kept: the Scene cache off, no
    scene file, or something Modo cannot be asked."""
    from . import cache_folder
    if not cache_folder.scene_cache():
        return None
    try:
        import lx
        path = lx.eval1('query sceneservice scene.file ? current')
        if not path:
            return None
        platform = lx.service.Platform()
        from .scene_reading import adapter_mark, reading_code
        from .evaluated import shutter_open
        return ('geometry', FORM, os.path.normcase(os.path.abspath(path)), bool(displaced),
                (platform.AppVersion(), platform.AppBuild()), adapter_mark(), reading_code(), _settings(time, displaced),
                # When the render cache places the surfaces (evaluated.shutter_open): the render camera's shutter moves it,
                # and a reading kept from before they were put back where they stand at time stood half a shutter early.
                ('moment', round(shutter_open(time), 9)))
    except Exception:
        return None


def standing(data, time):
    """Where the kept surfaces' items stand and how they are shaded, as digests: by each surface's item, its own and
    its parents' channels and its world matrix a frame before, at and after time; and the Shader Tree (every layer's
    place and channels) with the render camera's. None where a surface's item is not a mesh or a mesh instance (a
    replicator's copies, a proxy's): its surfaces come only from Modo's render cache."""
    import lx
    import modo
    scene = modo.Scene()
    read = lx.object.Scene(scene).Channels(None, float(time))
    step = 1.0 / max(float(scene.fps or 24.0), 1.0)
    from .host import world_matrix
    places = {}
    for identity in sorted({surface.get('source_item') for surface in data.get('surfaces') or ()}):
        try:
            item = scene.item(identity)
        except (LookupError, TypeError, ValueError):
            return None
        if item.type not in ('mesh', 'meshInst'):
            return None
        digest = hashlib.blake2b(digest_size=16)
        for moment in (time - step, time, time + step):
            digest.update(repr([round(v, 9) for v in world_matrix(item, moment)]).encode('utf-8'))
        held = item
        while held is not None:
            digest.update(held.id.encode('utf-8'))
            _channels(digest, lx.object.Item(held), read)
            held = held.parent
        places[identity] = digest.hexdigest()
    shading = hashlib.blake2b(digest_size=16)
    layer = lx.service.Scene().ItemTypeLookup('textureLayer')
    for item in scene.iterItems():
        if not item.TestType(layer):
            continue
        parent = item.parent
        shading.update(('%s<%s:%s;' % (item.id, parent.id if parent else '', item.parentIndex)).encode('utf-8'))
        _channels(shading, lx.object.Item(item), read)
    camera = scene.renderCamera
    if camera is not None:
        shading.update(camera.id.encode('utf-8'))
        _channels(shading, lx.object.Item(camera), read)
    return {'places': places, 'shading': shading.hexdigest(), 'shown': shown()}


def shown():
    """Which of the open scene's meshes and mesh instances Modo renders now (host.render_visible), as a digest. The
    places (standing) are only those of the kept surfaces' items: a mesh shown again, absent from a reading kept while
    it was hidden, changed none of them, and that reading was taken again without it (a tester, 2026-12-14: meshes
    hidden with their group in realtime never came back when shown, until a mesh's Render was switched)."""
    import modo
    from .host import render_visible
    digest = hashlib.blake2b(digest_size=16)
    # And how often Modo's hide commands have run (changes.HIDDEN): hiding changes no channel, so a reading kept while
    # meshes were hidden held for them shown again too (a tester, 2026-12-20).
    try:
        from .changes import HIDDEN
        digest.update(b'hidden %d;' % HIDDEN[0])
    except ImportError:
        pass
    scene = modo.Scene()
    for kind in ('mesh', 'meshInst'):
        for item in scene.items(kind, superType=False):
            if render_visible(item):
                digest.update(item.id.encode('utf-8') + b';')
    return digest.hexdigest()


def load(held_key):
    """The reading kept under held_key, the fingerprints it was read with and where its items stood (standing), or
    None."""
    if held_key is None:
        return None
    from . import cache_folder
    from . import evaluated  # noqa: F401  (its hook knows the rows a reading holds)
    held = cache_folder.kept(KIND, held_key)
    if not isinstance(held, tuple) or len(held) != 3:
        return None
    try:
        prints, frozen, stood = held
        data = pickle.loads(frozen)
    except Exception:
        return None
    if not isinstance(prints, dict) or not isinstance(data, dict) or not data.get('prototypes'):
        return None
    from .scene_reading import noted
    threading.Thread(target=noted, args=(KIND, held_key), daemon=True).start()
    return prints, data, stood


def changed(prints_before, prints_now, data):
    """The items whose surfaces are to be read again: every owner of a kept surface that is not a plain mesh with
    the fingerprint it had, and every plain mesh whose fingerprint is new or other."""
    owners = {held.get('item') for held in data.get('prototypes', {}).values()}
    again = {owner for owner in owners if not owner or prints_now.get(owner) is None or prints_now[owner] != prints_before.get(owner)}
    again |= {identity for identity, value in prints_now.items() if prints_before.get(identity) != value}
    return again


def keep(held_key, prints, data, stood):
    """Keep a reading just made, with the fingerprints it was read with and where its items stood: frozen now, before
    anything is changed in it, and written on a thread of its own."""
    if held_key is None or prints is None:
        return
    try:
        frozen = pickle.dumps(data, protocol=pickle.HIGHEST_PROTOCOL)
    except Exception as exc:
        LAST['not_kept'] = '%s: %s' % (type(exc).__name__, exc)
        return

    def write():
        from . import cache_folder
        from .scene_reading import noted
        cache_folder.keep(KIND, held_key, (prints, frozen, stood))
        noted(KIND, held_key)
    threading.Thread(target=write, daemon=True).start()


# ---- An edited mesh read without the render cache ----
# Where the render cache was read, each plain mesh it gave is read directly as well (the adapter's MR_mesh_matches:
# Modo's own triangulation, its own normal of each point for each polygon, its UV maps), and noted in the reading
# ('_direct') where the two are the very same, triangle for triangle, with the order its UV maps came in. Once such a
# mesh is edited, its surfaces are read directly (direct_prototypes), with no render cache made: on a tester's cars
# 269 of 334 meshes and 70 of 71 were the same; the others (a few polygons cut another way, subdivision surfaces) are
# read from the render cache as before.
DIRECT = '_direct'


class _Segment(__import__('ctypes').Structure):
    import ctypes as _c
    _fields_ = [('material', _c.c_char_p), ('part', _c.c_char_p), ('vertices', _c.c_void_p), ('vertexCount', _c.c_longlong),
                ('corners', _c.c_void_p), ('sizes', _c.c_void_p), ('faceCount', _c.c_longlong), ('normals', _c.c_void_p),
                ('uvCount', _c.c_int), ('uvs', _c.POINTER(_c.c_void_p))]


def _direct_bridge():
    import ctypes
    try:
        from . import evaluated
        bridge = evaluated._load()
        matches, surfaces = bridge.MR_mesh_matches, bridge.MR_mesh_surfaces
    except (AttributeError, ValueError, OSError):
        return None
    matches.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(_Segment), ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
    matches.restype = ctypes.c_int
    surfaces.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    surfaces.restype = ctypes.c_char_p
    return matches, surfaces


def _flat(held, typecode):
    """The array behind rows the render cache gave (rows.Rows, rows.Faces), or None where they are not one."""
    from array import array
    data = getattr(held, 'data', None)
    return data if isinstance(data, array) and data.typecode == typecode and data.itemsize == 4 else None


def _mesh(identity, time):
    import lx
    import modo
    item = modo.Scene().item(identity)
    if item.type != 'mesh':
        return None
    return modo.meshgeometry.MeshProvider.meshFromMeshChannel(lx.object.Item(item), 'deformed', float(time))


def verify(data, identities, time):
    """{identity: {'order': UV map names, 'by_part': bool}} for those of the meshes whose surfaces in data read
    directly are the very same (MR_mesh_matches)."""
    import ctypes
    bridge = _direct_bridge()
    if bridge is None:
        return {}
    matches = bridge[0]
    by_item = {}
    for proto in (data.get('prototypes') or {}).values():
        by_item.setdefault(proto.get('item'), []).append(proto)
    found = {}
    for identity in identities:
        protos = by_item.get(identity)
        if not protos:
            continue
        segments, keep = [], []
        for proto in protos:
            for segment in proto.get('segments') or ():
                vertices, faces = _flat(segment.get('vertices'), 'f'), segment.get('faces')
                corners, sizes = _flat(faces, 'i'), getattr(faces, 'counts', None)
                normals = _flat(segment.get('normals'), 'f') if segment.get('normals') else None
                uvs = [_flat(u, 'f') for u in segment.get('uv_sets') or ()]
                if vertices is None or corners is None or sizes is None or getattr(sizes, 'itemsize', 0) != 4 or \
                        (segment.get('normals') and normals is None) or any(u is None for u in uvs):
                    segments = None
                    break
                pointers = (ctypes.c_void_p * max(len(uvs), 1))(*[u.buffer_info()[0] for u in uvs])
                material = str(proto.get('material') or '').encode('utf-8')
                part = str(proto.get('part') or '').encode('utf-8')
                keep += [pointers, material, part]
                segments.append(_Segment(material, part, vertices.buffer_info()[0], len(vertices) // 3, corners.buffer_info()[0],
                                         sizes.buffer_info()[0], len(sizes), normals.buffer_info()[0] if normals is not None else None,
                                         len(uvs), ctypes.cast(pointers, ctypes.POINTER(ctypes.c_void_p))))
            if segments is None:
                break
        if not segments:
            continue
        try:
            mesh = _mesh(identity, time)
        except (LookupError, RuntimeError, TypeError, ValueError, AttributeError):
            continue
        if mesh is None:
            continue
        by_part = any(proto.get('part') for proto in protos)
        uv_count = segments[0].uvCount
        order = (ctypes.c_int * max(uv_count, 1))()
        array_type = _Segment * len(segments)
        if matches(mesh.__peekobj__(), int(by_part), array_type(*segments), len(segments), order) != 1:
            continue
        names = _uv_names(identity)
        found[identity] = {'order': [names[order[u]] for u in range(uv_count)], 'by_part': by_part}
    return found


def _uv_names(identity):
    """The mesh item's UV maps' names by name, as the adapter takes them."""
    import modo
    return sorted(str(m.name) for m in modo.Scene().item(identity).geometry.vmaps.uvMaps)


def direct_prototypes(identity, noted, before, time):
    """The mesh's surfaces read directly, as {prototype key in before: prototype}, in place of those before held for it;
    None where they cannot be (no longer one of a kind that matched, or its materials and parts are others)."""
    import struct
    import tempfile
    from array import array
    from hashlib import blake2b
    from .rows import Rows, Faces
    bridge = _direct_bridge()
    if bridge is None:
        return None
    mine = {key: proto for key, proto in (before.get('prototypes') or {}).items() if proto.get('item') == identity}
    if not mine:
        return None
    try:
        mesh = _mesh(identity, time)
    except (LookupError, RuntimeError, TypeError, ValueError, AttributeError):
        return None
    if mesh is None:
        return None
    handle, path = tempfile.mkstemp(prefix='MoonRay-surfaces-', suffix='.bin')
    os.close(handle)
    try:
        # n-gons refused (2): the render cache cut some otherwise than Modo's triangulation (verify passed them only as they were).
        if bridge[1](mesh.__peekobj__(), path.encode('utf-8'), int(bool(noted.get('by_part', False))) | 2):
            return None
        with open(path, 'rb') as stream:
            held = stream.read()
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    if held[:4] != b'MRS1':
        return None
    at = 4

    def number():
        nonlocal at
        value, = struct.unpack_from('<i', held, at)
        at += 4
        return value

    def text():
        nonlocal at
        size = number()
        at += size
        return adapter_text(held[at - size:at])

    def floats(count):
        nonlocal at
        values = array('f')
        values.frombytes(held[at:at + 4 * count])
        at += 4 * count
        return values
    names = [text() for _ in range(number())]
    try:
        chosen = [names.index(name) for name in noted.get('order') or ()]
    except ValueError:
        return None
    read = {}
    for _ in range(number()):
        material, part, corners = text(), text(), number()
        positions, normals = floats(3 * corners), floats(3 * corners)
        uvs = [floats(2 * corners) for _ in names]
        read[(material, part)] = (corners, positions, normals, [uvs[u] for u in chosen])
    by_key = {(proto.get('material') or '', proto.get('part') or ''): key for key, proto in mine.items()}
    if set(by_key) != set(read):
        return None

    def rows(values, width, kind):
        return Rows(values, width, 'direct:%s:%d:%s' % (kind, width, blake2b(memoryview(values), digest_size=16).hexdigest()))
    made = {}
    for key, (corners, positions, normals, uvs) in read.items():
        old = mine[by_key[key]]
        indices, sizes = array('i', range(corners)), array('i', [3]) * (corners // 3)
        mark = blake2b(memoryview(indices), digest_size=16)
        mark.update(memoryview(sizes))
        segment = {'face_varying': True, 'joined': True, 'vertices': rows(positions, 3, 'p'),
                   'faces': Faces(indices, sizes, 'direct-faces:' + mark.hexdigest()), 'radii': [], 'velocities': [],
                   'normals': rows(normals, 3, 'n'), 'uv_sets': [rows(u, 2, 'uv') for u in uvs]}
        made[by_key[key]] = dict(old, segments=[segment])
    return made


def displaces(scene=None):
    """Whether anything in the scene may have Modo displace meshes: a Shader Tree layer whose effect is Displacement or
    Vector Displacement, switched on or not, or a Scene Proxy, whose own scene may have one. Where nothing does, Modo's
    render cache gives the same meshes read displaced or not."""
    import modo
    scene = scene or modo.Scene()
    for layer in scene.items('textureLayer', superType=True):
        try:
            if 'displace' in str(layer.channel('effect').get() or '').lower():
                return True
        except (AttributeError, LookupError, RuntimeError, TypeError):
            continue
    from .evaluated import _proxied
    return bool(_proxied(scene))


def bypass(only, before, time, displaced):
    """before with the surfaces of those of only that can be read directly so read (direct_prototypes), and the
    items left for the render cache; (None, only) where none could be."""
    noted = before.get(DIRECT) or {}
    if not noted or (displaced and displaces()):
        return None, set(only)
    prototypes = dict(before.get('prototypes') or {})
    left = set()
    for identity in only:
        made = direct_prototypes(identity, noted[identity], before, time) if identity in noted else None
        if made is None:
            left.add(identity)
            continue
        prototypes.update(made)
    if left == set(only):
        return None, left
    LAST['read_directly'] = len(set(only) - left)
    return dict(before, prototypes=prototypes, surfaces=[dict(s) for s in before.get('surfaces') or ()]), left

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's evaluated geometry kept between Modo's sessions, mesh by mesh (the Scene cache, cache_folder).

A whole reading of Modo's render cache (evaluated.capture) is most of a cold start's wait: on a tester's car, 45 s of
46 after one mesh had been moved a millimetre, as an unsaved scene is never taken from the scene-read cache
(scene_reading). Yet every one of its 345 meshes made its surfaces from itself alone. So the last reading is kept on
disk with a fingerprint of each mesh it read (its points, polygons, tags and maps, by the geometry adapter's
MR_mesh_digests, and its own channels), and a cold start reads again only the surfaces of meshes whose fingerprint
changed, or that are not plain meshes (instanced from other scenes, generated, deformed, streamed); the others are
taken from the kept reading (evaluated.capture's only/before), with each surface's place and visibility listed anew.
What is read of plain meshes, all of them the first time, is read from the meshes themselves (straight, bypass,
scene_meshes) and not cut up again by the render cache. Where nothing changed (no mesh's fingerprint, no surface's item's place or
channels, nor the Shader Tree: standing), Modo's render cache is not made at all, and the kept surfaces are taken
whole: making it was a cold start's 8 s on a tester's car even with every mesh kept.

What else makes surfaces is in the key the reading is kept under: the scene file's path, whether Modo
displaced them (and then every Shader Tree layer's channels and the images they name, as Modo's displacement reads
them), the render item's channels, Modo's version, the adapter and the kit's reading code. Not the moment: a plain
mesh's fingerprint is taken at the moment read, and what is not a plain mesh is read again every time, so one kept
reading serves every frame of an animation; it is written again only where a plain mesh changed."""
import codecs
import contextlib
import hashlib
import os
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
    """Text the geometry adapter wrote (MR_geometry_snapshot_*'s JSON, MR_scene_meshes' names): UTF-8, but a polygon
    tag, as Modo's render cache gives it (MaterialPTag, PartPTag), is in Windows' own code page. A tester's scene,
    2026-12-13: a material tag 'SteckerSchwarz_Glänzend' came as 0xE4 for its 'ä', and the reading failed
    (UnicodeDecodeError), or, read with replacements, matched no material of the Shader Tree."""
    return raw.decode('utf-8', errors='moonray-system-code-page')


# The Render item's channels that say which picture is made of the scene, not what is in it: its size, the shape of its pixels, the
# region and the frames of a render. (seen_by_size: where a mesh hangs on them all the same.)
PICTURE = frozenset(('resX', 'resY', 'pAspect', 'region', 'regX0', 'regX1', 'regY0', 'regY1', 'first', 'last', 'step'))
# The form of what is kept: one kept in another is not taken.
FORM = 3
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


def _digests(call, meshes, scene=None):
    """The adapter's digest of each mesh, in order (None where it has none), and what its polygons are, six numbers a mesh
    (plain faces of three corners, of four, of more, subdivision surfaces, faces of fewer than three corners, anything else)
    or None: all in one call, several meshes at a time each by one of the machine's threads (MR_mesh_digests; all by this one
    where Modo did not finish reading the scene file so before: unfinished); by an older adapter one after another, which took
    15 to 22 s over a car's 213 meshes."""
    import ctypes
    from . import evaluated, scene_reading, unfinished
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
        adapter = scene_reading.adapter_mark()
        threads = 1 if unfinished.refused(adapter, scene) else 0
        with unfinished.under_way(adapter, scene) if threads != 1 and count > 1 else contextlib.nullcontext():
            made = many((ctypes.c_void_p * count)(*addresses), count, words, kinds, threads)
        if made == 0:
            held = words.raw
            return [(held[33 * i:33 * i + 32], tuple(kinds[6 * i:6 * i + 6])) if held[33 * i] else (None, None) for i in range(count)]
    found = []
    for address in addresses:
        held = call(address)
        found.append((held if held and not held.startswith(b'!') else None, None))
    return found


def of_the_picture(name):
    """Whether a channel of the Render item is one of the picture's (PICTURE), or one of the kit's render settings, which no mesh is
    made by (render_channels: what they say of the meshes, whether they are read as modeled or as Modo evaluates them, is asked apart)."""
    return name in PICTURE or name.startswith('mr_')


def _channels(digest, item, read, but=None):
    """The item's own channels' values into digest: numbers and text, not objects (its mesh, its matrices). but: a channel's
    name -> whether it is left out."""
    import lx
    integer, number, text = lx.symbol.i_TYPE_INTEGER, lx.symbol.i_TYPE_FLOAT, lx.symbol.i_TYPE_STRING
    for index in range(item.ChannelCount()):
        try:
            if but is not None and but(item.ChannelName(index)):
                continue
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
        for name in ('smoothWeight', 'normalMethod', 'smoothCrease'):
            try:
                values.append(read.Integer(raw, raw.ChannelLookup(name)))
            except (LookupError, RuntimeError, TypeError, ValueError, AttributeError):
                values.append(None)
        parts.append('%s=%r' % (material.id, values))
    return hashlib.blake2b(';'.join(parts).encode('utf-8', errors='replace'), digest_size=16).hexdigest()


def _left_to_the_cache(scene):
    """The meshes read from Modo's render cache alone, not from themselves: those something of its type 'deform' bends (a Morph
    Mix, an MDD cache), which were never compared. A rig's, a Morph Influence's, a falloff's are read from their evaluated
    mesh, which holds what bends them (tools/probe_cl_straight.py, PROBE_POSE): a joint turned reads a dragon of 78,000
    subdivided polygons again in 6 s, by the render cache in 13. None where Modo cannot be asked."""
    from . import shapes
    return shapes.bent(scene, by='deform')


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
    from .incremental import own_geometry
    bent = _left_to_the_cache(scene)
    if bent is None:
        return None
    earlier = {}
    smoothing = _smoothing(scene, read)
    # (Taken whether or not it serves: what is told of from here on is an edit of what is read now. Left as it was, the first reading of
    # a scene had anything edited still, and the second looked every mesh over again: 3 s for a car's.)
    heard = _EDITS.heard(watched) if watched is not None and (identities is None or watched.get('smoothing') == smoothing) else None
    if watched is not None and watched.get('smoothing') == smoothing:
        # Only where nothing else makes a mesh's geometry (no mesh operations, no kind of item not known to make none)
        # does an edit of the mesh's item say all there is to know.
        if heard is not None and watched.get('time') == float(time) and watched.get('moment') == _moment(time) and own_geometry(scene):
            earlier = {identity: value for identity, value in (watched.get('prints') or {}).items() if identity not in heard}
    found = {}
    from time import perf_counter as clock
    waiting = []
    kept = 0
    began = clock()
    from . import scene_steps
    meshes = scene.items('mesh', superType=False)
    if identities is None:
        scene_steps.step('Looking the meshes over', ': %d' % len(meshes))
    for item in meshes:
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
    for (identity, raw, mesh), (held, kinds) in zip(waiting, _digests(call, [mesh for _, _, mesh in waiting], scene.filename)):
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

            def _set(self, item, index=None):
                # A channel (index) or a tag of an item. Of the Render item, one of the picture's (of_the_picture), or the kit's
                # record of its render settings, is noted apart (quiet).
                try:
                    held = lx.object.Item(item)
                    if held.Type() == lx.service.Scene().ItemTypeLookup('polyRender') and (index is None or of_the_picture(held.ChannelName(index))):
                        heard.mark(held.Ident(), 'picture')
                        return
                except (RuntimeError, LookupError, TypeError):
                    pass
                self._item(item)

            def sil_ChannelValue(self, action, item, index):
                self._set(item, index)

            def sil_ItemTag(self, item, *args):
                self._set(item)
            sil_ItemAdd = sil_ItemRemove = sil_ItemParent = sil_ItemChild = _item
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

    def mark(self, identity, among='edited'):
        for held in _SESSION.values():
            if identity is None:
                held['everything'] = True
            else:
                held.setdefault(among, set()).add(identity)

    def quiet(self, held):
        """Whether nothing was told of since held's fingerprints were taken (and something was listening), or nothing but the
        picture's size and the render's settings, where Modo cuts no mesh by the picture's pixels."""
        if self.listener is None or held.get('everything', True) or held.get('edited'):
            return False
        return not held.get('picture') or not (held.get('displaced', True) or cut_by_view())

    def heard(self, held):
        """The items edited since held's fingerprints were taken, cleared for the next; None where anything may have
        changed, or nothing was listening."""
        if self.listener is None:
            return None
        everything, edited = held.get('everything', True), set(held.get('edited') or ()) | set(held.get('picture') or ())
        held['everything'], held['edited'], held['picture'] = False, set(), set()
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
    # Another size of the picture or another number of samples makes no other mesh, unless Modo cuts them by the picture's pixels: a
    # car's 20 million triangles were read anew for each, 11 s of Modo's thread (the user, 2026-12-30: "at high resolutions, both
    # cpu/gpu stalls").
    _channels(digest, lx.object.Item(scene.renderItem), read, None if displaced or cut_by_view(scene) else of_the_picture)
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
    proxy's), or the scene has a replicator, one with no copies yet too: such surfaces come only from Modo's render
    cache."""
    import lx
    import modo
    scene = modo.Scene()
    if scene.items('replicator', superType=False):
        return None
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
    # meshes were hidden held for them shown again too (a tester, 2026-12-20). In another session of Modo as many were run on
    # other items.
    try:
        from .changes import HIDDEN, SESSION
        digest.update(b'hidden %d%s;' % (HIDDEN[0], SESSION if HIDDEN[0] else b''))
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
        from . import runs
        prints, frozen, stood = held
        data = runs.thaw(frozen)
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


def may_be_hidden():
    """Whether something in the open scene may be hidden by one of Modo's hide commands (changes.hiding), as far as is known."""
    try:
        from .changes import hiding
        return bool(hiding())
    except (ImportError, AttributeError):       # nobody listens
        return False


def keep(held_key, prints, data, stood):
    """Keep a reading just made, with the fingerprints it was read with and where its items stood: frozen now, before
    anything is changed in it, and written on a thread of its own. Not one of a scene in which something may be hidden by Modo's
    hide commands: the scene opened again shows it, and the reading kept from before is right for it."""
    if held_key is None or prints is None:
        return
    if may_be_hidden():
        LAST['not_kept'] = 'something may be hidden by a command'
        return
    try:
        from . import runs
        frozen = runs.freeze(data)
    except Exception as exc:
        LAST['not_kept'] = '%s: %s' % (type(exc).__name__, exc)
        return

    def write():
        from . import cache_folder, scene_steps
        from .scene_reading import noted
        scene_steps.kept("the scene's meshes", lambda: cache_folder.keep(KIND, held_key, (prints, frozen, stood)))
        noted(KIND, held_key)
    threading.Thread(target=write, daemon=True).start()


# ---- Meshes read without the render cache ----
# A plain mesh is read straight from itself, by all of the processor's threads (scene_meshes), the render cache then asked
# only which surfaces there are. One whose surfaces it lists just as read is noted in the reading ('_direct', with its UV
# maps' names); once edited, it is read so again, with no render cache made at all.
DIRECT = '_direct'


def _rendered(identity):
    """Whether the open scene has the item, and Modo renders it."""
    import modo
    from .host import render_visible
    try:
        return render_visible(modo.Scene().item(identity))
    except LookupError:
        return False


def straight(identities, time, displaced=False):
    """Those of the mesh items (None: of all the scene's) that Modo renders and that are not left to its render cache
    (_left_to_the_cache), nor, displaced, displaced by any layer, read straight from their meshes where they can be:
    {identity: scene_meshes.Mesh}."""
    import modo
    from . import scene_meshes
    from .host import render_visible
    scene = modo.Scene()
    items = [item for item in scene.items('mesh', superType=False) if identities is None or item.id in identities]
    if identities is None:
        bent = _left_to_the_cache(scene)
        if bent is None:
            return {}
        items = [item for item in items if item.id not in bent]
    return scene_meshes.read([item.id for item in items if render_visible(item)], time, displacing(scene) if displaced else ())


def _on(item, channel='enable'):
    """Whether a channel of a Shader Tree item is on, not 0; one that cannot be told counts as on."""
    try:
        return bool(item.channel(channel).get())
    except (AttributeError, LookupError, RuntimeError, TypeError):
        return True


def cut_by_view(scene=None):
    """Whether Modo cuts subdivision surfaces by the view, finer where they are near (the Render item's Adaptive Subdivision). Where
    it cannot be told, it does."""
    try:
        if scene is None:
            import modo
            scene = modo.Scene()
        return bool(scene.renderItem.channel('subdAdapt').get())
    except (AttributeError, LookupError, RuntimeError, TypeError):
        return True


def displacing(scene=None):
    """The Shader Tree's layers that have Modo displace the surfaces under them, by identity: those whose effect is
    Displacement or Vector Displacement, and that are on, as the masks they are in are. (Modo's render cache lists one that is
    off with a surface all the same, and does not displace by it: tools/probe_cl_made_meshes.py, displaced.)"""
    import modo
    found = set()
    for layer in (scene or modo.Scene()).items('textureLayer', superType=True):
        try:
            if 'displace' not in str(layer.channel('effect').get() or '').lower():
                continue
        except (AttributeError, LookupError, RuntimeError, TypeError):
            continue
        on, held = _on(layer) and _on(layer, 'opacity'), getattr(layer, 'parent', None)
        while on and held is not None and held.type == 'mask':
            on, held = _on(held), held.parent
        if on:
            found.add(layer.id)
    return found


def displaces(scene=None):
    """Whether anything in the scene may have Modo displace meshes: a layer that does (displacing), or a Scene Proxy, whose
    own scene may have one. Where nothing does, Modo's render cache gives the same meshes read displaced or not."""
    import modo
    scene = scene or modo.Scene()
    if displacing(scene):
        return True
    from .evaluated import _proxied
    return bool(_proxied(scene))


def placed(data, time):
    """Each surface of a reading put where its item now stands, where all of them were found to stand with their items
    (incremental.standing): with an edited mesh read from itself (bypass), no render cache is needed to tell. Whether it
    could be done: not where a surface is no mesh's and no mesh instance's, nor where the scene has a replicator, whose
    copies stand on the points of a mesh that may be the one edited."""
    import modo
    from .host import world_matrix
    scene = modo.Scene()
    if scene.items('replicator', superType=False):
        return False
    stands = {}
    for surface in data.get('surfaces') or ():
        identity = surface.get('source_item')
        if identity not in stands:
            try:
                item = scene.item(identity)
            except (LookupError, TypeError, ValueError):
                return False
            if item.type not in ('mesh', 'meshInst'):
                return False
            stands[identity] = world_matrix(item, float(time))
        held, now = surface.get('matrix'), stands[identity]
        # The place it was read with where that is the same but for its last digits, which differ between the render
        # cache's and the item's: a new one has the renderer place it again (incremental.refresh_transforms).
        if not held or len(held) != 16 or any(abs(a - b) > 1e-6 * max(1.0, abs(b)) for a, b in zip(held, now)):
            surface['matrix'] = list(now)
    return True


def bypass(only, before, time, displaced):
    """The surfaces of those of only that can be read straight from their meshes so read, with no render cache: (before
    with them, the items left for the render cache, the meshes of those that were read all the same: whose surfaces are
    others now, as after a material was given to some of their polygons). (None, only, ...) where none could be. Where
    the surfaces stand is as before has it."""
    from . import scene_meshes
    noted, left = before.get(DIRECT) or {}, set(only)
    # (Not one that is hidden now: it is there to be read, but its surfaces are none of the scene's any more.)
    mine = {identity for identity in left if identity in noted and _rendered(identity)}
    prototypes = dict(before.get('prototypes') or {})
    if mine and displaced:
        layers = displacing()
        for surface in (before.get('surfaces') or ()) if layers else ():
            if layers & set(surface.get('layers') or ()):
                mine.discard((prototypes.get(str(surface.get('source_id'))) or {}).get('item'))
    read = scene_meshes.read(sorted(mine), time) if mine else {}
    places = {}
    for key, held in prototypes.items():
        if held.get('item') in read:
            places.setdefault(held['item'], []).append((scene_meshes.tags(held), key))
    for identity, mesh in list(read.items()):
        held = places.get(identity) or []
        # Its UV maps too: which of them the surfaces hold is the render cache's to say.
        if sorted(tags for tags, _ in held) != sorted(mesh.surfaces) or mesh.maps != noted[identity].get('maps'):
            continue
        for _, key in held:
            prototypes[key] = scene_meshes.filled(prototypes[key], mesh, prototypes[key])
        left.discard(identity)
        read.pop(identity)
    if left == set(only):
        return None, left, read
    LAST['read_directly'] = len(set(only) - left)
    return dict(before, prototypes=prototypes, surfaces=[dict(s) for s in before.get('surfaces') or ()]), left, read

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The scene as Modo's thread last read it whole, kept by the Scene cache for the next cold start (cache_folder): a
car's reading held Modo for most of a minute, to give the same lists as last time when nothing had changed.

A reading is kept under a hash of what it was made from: the scene file's content and path, the frame, which meshes are
shown (hiding one is no change to Modo), whether Modo's evaluated geometry was read, Modo's version, the kit's code that makes a reading (reading_code) and the geometry
adapter that makes it with that code (adapter_mark), and the camera it is seen through (host.rendered_camera). It is taken
again only while the open scene has no unsaved changes (Modo's scene.changed, or none since it was opened:
scene_watch.as_opened), and only where the files the scene names (its images among them) stand as they did when it was read
(assets.signature) and the preferences it asked for (the environment's lighting, the working space: native.settings_asked)
still answer as they did; otherwise the scene is read from Modo as before."""
import hashlib
import json
import os
import threading

# The form of a kept reading: one kept in another is not taken. 2: its rows' runs beside its pickle (runs.py). 3: the
# preferences it asked for beside it, and the camera in its key.
FORM = 3
# Each scene file's digest, with how the file stood as it was taken (_stands); one is taken at a time.
_DIGESTS = {}
_DIGESTING = threading.Lock()
# One note is written at a time (noted): a scene's whole reading and its meshes' are kept at about the same time.
_NOTING = threading.Lock()
BLOCK = 32 * 1024 * 1024


def _stands(path):
    stat = os.stat(path)
    return stat.st_size, stat.st_mtime_ns


def _named(path):
    return os.path.normcase(os.path.abspath(path))


def file_digest(path):
    """The digest of a file's content, taken once for as long as the file's size and time stand, by whoever asks first: a
    thread of opening.py's, while Modo still opens the scene. Whoever asks meanwhile waits for it."""
    name = _named(path)
    with _DIGESTING:
        stood = _stands(path)
        held = _DIGESTS.get(name)
        if held is not None and held[0] == stood:
            return held[1]
        digest = hashlib.blake2b(digest_size=16)
        # In large blocks: Python's lock is asked for twice at each, and Modo's thread may hold it a tenth of a second at a
        # time while it opens a scene (12 s for a car's 374 MB in blocks of 8 MB).
        block = memoryview(bytearray(max(1, min(BLOCK, stood[0]))))
        with open(path, 'rb', buffering=0) as stream:
            while True:
                size = stream.readinto(block)
                if not size:
                    break
                digest.update(block[:size])
        found = digest.hexdigest()
        if _stands(path) == stood:
            _DIGESTS[name] = (stood, found)
        return found


def key(evaluated):
    """What a reading of the open scene is kept under, or None where none may be kept or taken: the Scene cache off,
    no file, unsaved changes, or something that may be hidden by Modo's hide commands (which are not saved with it)."""
    from . import cache_folder
    if not cache_folder.scene_cache():
        return None
    try:
        import lx
        # Modo counts changes in some scenes as it opens them (two in a car's of 374 MB), with nothing edited.
        from . import scene_watch
        if int(lx.eval1('query sceneservice scene.changed ? current')) and not scene_watch.as_opened():
            return None
        path = lx.eval1('query sceneservice scene.file ? current')
        if not path or not os.path.isfile(path):
            return None
        platform = lx.service.Platform()
        version = (platform.AppVersion(), platform.AppBuild())
        moment = float(lx.service.Selection().GetTime())
        # Read for MoonLightIPR it is kept apart where that is another reading (host.reading_rule). And by its camera: a
        # reading holds the one it is seen through alone, and the preview may look through one of its own (host.through).
        # Kept without it, a scene read through one camera came back through it with another chosen, in an export too
        # (0.6.4 and 0.6.4.1).
        import modo
        from .host import reading_rule, rendered_camera
        from .geometry_cache import may_be_hidden, shown
        if may_be_hidden():
            return None
        camera = getattr(rendered_camera(modo.Scene()), 'id', None)
        return ('scene', FORM, _named(path), file_digest(path), moment, bool(evaluated), version,
                reading_code(), adapter_mark(), reading_rule(), shown(), camera)
    except Exception:
        return None


_ADAPTER = []


def adapter_mark():
    """The geometry adapter the kit reads with (bin/MoonRayGeometry.lx, where evaluated._load finds it), by its size
    and time. It makes a reading as much as the kit's code does (the Shader Tree layers each surface takes, the meshes
    handed over), so a reading kept by another adapter is not taken: a reading kept by the adapter before 0.5.5.1 was
    taken by 0.5.5.1's, and showed a Group mask's material on every surface where 0.5.5.1 puts it on the group's
    members. The evaluated geometry kept mesh by mesh (geometry_cache) goes by it too. '-' where there is none."""
    if not _ADAPTER:
        here = os.path.dirname(os.path.realpath(__file__))
        path = os.path.join(os.path.dirname(os.path.dirname(here)), 'bin', 'MoonRayGeometry.lx')
        try:
            stat = os.stat(path)
            _ADAPTER.append('%d:%d' % (stat.st_size, stat.st_mtime_ns))
        except OSError:
            _ADAPTER.append('-')
    return _ADAPTER[0]


_READING_CODE = []


def reading_code():
    """What makes a reading, as a digest: the kit's modules host.py reaches through its imports (host.snapshot and
    what it calls), as their files hold them. Kept by it in place of the kit's installation, which every install
    changed: a kit installed again, or one whose reading is the same (the preview window, the engines, the preferences
    changed), finds the readings it kept; one whose reading changed reads anew."""
    if _READING_CODE:
        return _READING_CODE[0]
    import re
    here = os.path.dirname(os.path.abspath(__file__))
    pattern = re.compile(r'from \.(\w+) import|from \. import ([\w, ]+)')
    seen, todo = set(), ['host']
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        path = os.path.join(here, name + '.py')
        if not os.path.isfile(path):
            continue
        seen.add(name)
        with open(path, 'r', encoding='utf-8', errors='replace') as stream:
            text = stream.read()
        for one, many in pattern.findall(text):
            todo.extend([one] if one else [part.strip() for part in many.split(',') if part.strip()])
    digest = hashlib.blake2b(digest_size=16)
    for name in sorted(seen):
        with open(os.path.join(here, name + '.py'), 'rb') as stream:
            digest.update(name.encode('utf-8') + b'\0' + stream.read())
    _READING_CODE.append(digest.hexdigest())
    return _READING_CODE[0]


def _note(path):
    """Where it is noted which readings of the scene file path were kept or taken last (noted)."""
    from . import cache_folder
    return cache_folder.root() / 'Scenes' / (hashlib.blake2b(_named(path).encode('utf-8'), digest_size=16).hexdigest() + '.last')


def _noted(path):
    try:
        held = json.loads(_note(path).read_text(encoding='utf-8'))
        return held if isinstance(held, dict) else {}
    except (OSError, ValueError):
        return {}


# What of a reading's key is another once its scene was saved anew, or once Modo, the kit or its adapter that read it are others: by its place
# in the key (key, geometry_cache.key). A reading of an earlier one is never taken again.
VERSION = {'Scenes': (1, 3, 6, 7, 8), 'Geometry': (1, 4, 5, 6)}
# How many readings of one version of a scene stay: seen through another camera, at another frame or for another engine, each is one.
AT_MOST = 2


def _version(kind, held_key):
    return hashlib.blake2b(repr([held_key[place] for place in VERSION[kind]]).encode('utf-8'), digest_size=16).hexdigest()


def _key_in(path):
    """The key a file of the Scene cache was kept under, off its beginning; None where it cannot be told (a packed one, noted as it was
    kept)."""
    import ast
    import struct
    with open(path, 'rb') as stream:
        start = stream.read(24)
        if start[:8] == b'MRRUNS1\n':
            stream.seek(24 + 9 * struct.unpack_from('<Q', start, 8)[0])
            start = b''
        elif start[:1] != b'\x80':
            return None
        start += stream.read(65536)
    # A pickle of (the key's words, what is kept): its words are the first text in it.
    at = 2 + (9 if start[2:3] == b'\x95' else 0)
    if start[at:at + 1] == b'\x8c':
        size, at = start[at + 1], at + 2
    elif start[at:at + 1] == b'X':
        size, at = struct.unpack_from('<I', start, at + 1)[0], at + 5
    else:
        return None
    found = ast.literal_eval(start[at:at + size].decode('utf-8'))
    return found if isinstance(found, tuple) and len(found) > 2 else None


_LOOKED_OVER = set()


def _superseded(kind, held_key, held):
    """The scene's note with the reading under held_key among those kept of it, and the files of kind it takes the place of: those of
    earlier versions of the scene's file, or read by what reads it no longer, and past AT_MOST the least lately used of this one. A car left
    1.8 GB with each save, until 10 GB of either kind were full (the user, 2026-12-31: "keeps only the newest version of each scene")."""
    from . import cache_folder
    if kind not in VERSION or len(held_key) <= max(VERSION[kind]):
        return []       # (not a key that says what it is a version of: it takes nobody's place)
    name, version = cache_folder._file(kind, held_key).name, _version(kind, held_key)
    mine = held.setdefault('kept', {}).setdefault(kind, {})
    mine[name] = version
    folder = cache_folder.root() / kind
    if kind not in _LOOKED_OVER:
        # Those kept before notes were made of them, once: this scene's are told from the others' by their own words.
        _LOOKED_OVER.add(kind)
        for path in folder.glob('*.bin'):
            if path.name not in mine:
                try:
                    found = _key_in(path)
                    if found is not None and found[2] == held_key[2]:
                        mine[path.name] = _version(kind, found)
                except (OSError, ValueError, SyntaxError, IndexError, UnicodeDecodeError, RecursionError):
                    pass

    def used(other):
        try:
            return (folder / other).stat().st_mtime
        except OSError:
            return 0.0
    same = sorted((other for other in mine if mine[other] == version and other != name), key=used, reverse=True)
    return [other for other in mine if mine[other] != version] + same[AT_MOST - 1:]


def noted(kind, held_key):
    """The reading kept or taken under held_key, in the folder kind (Scenes, whole, or geometry_cache's Geometry), noted by its
    scene's file, for the next time that file is opened (opening.py); and those it takes the place of let go, once it is there."""
    try:
        from . import cache_folder
        path, name = held_key[2], cache_folder._file(kind, held_key).name
        entry = [held_key[3], name] if kind == 'Scenes' else name
        with _NOTING:
            held = _noted(path)
            stood = json.dumps(held, sort_keys=True)
            held[kind] = entry
            # (Only once the new one is there: written whole, read back and compared, runs.write.)
            if (cache_folder.root() / kind / name).is_file():
                for other in _superseded(kind, held_key, held):
                    try:
                        (cache_folder.root() / kind / other).unlink()
                    except FileNotFoundError:
                        pass
                    except OSError:
                        continue        # (another Modo reads it: the next time)
                    del held['kept'][kind][other]
            if json.dumps(held, sort_keys=True) == stood:
                return
            note = _note(path)
            staged = note.with_name(note.name + '.tmp')
            note.parent.mkdir(parents=True, exist_ok=True)
            staged.write_text(json.dumps(held), encoding='utf-8')
            os.replace(str(staged), str(note))
    except (OSError, IndexError, TypeError, ValueError):
        pass


def last(path, digest):
    """The file a start of the scene file path, now of this digest, is likely to ask for: its whole reading as last kept or
    taken, where the file is still the one read; else its meshes', which are looked over one by one. None where neither is
    kept."""
    from . import cache_folder
    from .geometry_cache import KIND
    held = _noted(path)
    whole = held.get('Scenes')
    if isinstance(whole, list) and len(whole) == 2 and whole[0] == digest:
        found = cache_folder.root() / 'Scenes' / str(whole[1])
        if found.is_file():
            return str(found)
    if isinstance(held.get(KIND), str):
        found = cache_folder.root() / KIND / held[KIND]
        if found.is_file():
            return str(found)
    return None


def files(scene):
    """How the files a reading names stand on disk (assets.signature), or None where that cannot be told."""
    try:
        from .assets import signature
        return signature(scene)
    except Exception:
        return None


def held(held_key):
    """Whether a reading is kept under held_key (said before it is taken back; load still checks it)."""
    if held_key is None:
        return False
    from . import cache_folder
    try:
        return cache_folder.scene_cache() and cache_folder._file('Scenes', held_key).is_file()
    except OSError:
        return False


# Of the reading last kept or taken back: what it is kept under, how the files it names stood, and the preferences it asked for.
_LAST = [None, None, {}]


def stands(held_key):
    """Whether the reading last kept or taken back is this one, and would be taken back again now (load): the files it names stand as they did and
    the preferences it asked for answer as they did. Whoever still has it need not have it from the disk."""
    named, standing, asked = _LAST
    if held_key is None or named != held_key or standing is None:
        return False
    from . import native
    from .assets import signature
    try:
        return (all(native.setting_stored(name) == stood for name, stood in asked.items()) and
                signature(None, [name for name, _ in standing]) == standing)
    except Exception:
        return False


def load(held_key):
    """The reading kept under held_key, where the files it names stand as they did and the preferences it asked for answer
    as they did; else None."""
    if held_key is None:
        return None
    from . import cache_folder
    held = cache_folder.kept('Scenes', held_key)
    if not isinstance(held, tuple) or len(held) != 3:
        return None
    from . import native
    if any(native.setting_stored(name) != stood for name, stood in held[2].items()):
        return None
    try:
        # The rows Modo handed over are known to the scene's digest by evaluated's hook (scene_digest.FLAT), set as it
        # loads: a reading taken from here never read Modo, and hashing its rows failed ("unmarshallable object").
        from . import evaluated  # noqa: F401
        from . import runs
        scene = runs.thaw(held[0])
    except Exception:
        return None
    if held[1] is None or files(scene) != held[1]:
        return None
    _LAST[:] = held_key, held[1], dict(held[2])
    threading.Thread(target=noted, args=('Scenes', held_key), daemon=True).start()
    return scene


def read(held_key, make):
    """The open scene's reading as make() makes it from Modo, kept under held_key for the next cold start (not where that is
    None) with the preferences it asked for."""
    if held_key is None:
        return make()
    from . import native
    with native.settings_asked() as asked:
        scene = make()
    keep(held_key, freeze(scene), scene, asked)
    return scene


def freeze(scene):
    """A reading just made, as it stands before anything is changed in it (runs.freeze); None where it cannot be."""
    try:
        from . import runs
        return runs.freeze(scene)
    except Exception:
        return None


def keep(held_key, frozen, scene, asked=None):
    """Keep a reading (frozen) under held_key for the next cold start, with the preferences it asked for and how they stood
    ({name: value}, native.settings_asked), written on a thread of its own."""
    if held_key is None or frozen is None:
        return
    standing = files(scene)
    if standing is None:
        return
    _LAST[:] = held_key, standing, dict(asked or {})

    def write():
        from . import cache_folder, scene_steps
        scene_steps.kept('the scene', lambda: cache_folder.keep('Scenes', held_key, (frozen, standing, dict(asked or {}))))
        noted('Scenes', held_key)
    threading.Thread(target=write, daemon=True).start()

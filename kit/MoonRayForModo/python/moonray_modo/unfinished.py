# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A reading of meshes Modo did not live to finish, borne in mind: the next one of that scene is made the old way.

The kit reads a scene's meshes on all of the processor's threads (scene_meshes, geometry_cache's fingerprints), which asks
more of Modo than its own render cache does, that reads them on one. No scene is known to end Modo by it. Should one, or
should Modo hang in it and be closed by force, it would do the same to the user each time the scene is opened: so that scene
is read by the render cache alone from then on, and its fingerprints are taken on one thread; after a second scene, so is
every scene. It holds for the geometry adapter that read them: another, as after an update of the kit, is tried anew.

That a reading is under way a file says, which the Modo that reads holds open: Windows lets nobody move or delete it
meanwhile, so one that can be moved is of a Modo that is gone. One done with is emptied first.

MOONRAY_MODO_STRAIGHT_MESHES: 0, no scene's meshes are read so; 1, every scene's are, whatever is noted."""
import contextlib
import json
import os
import tempfile
import time
from pathlib import Path

NOTES = 'straight-meshes.json'
MARKS = 'straight-meshes-%s.reading'
# After as many scenes no scene is read so.
ENOUGH = 2


def _folder():
    """This computer's own, whichever cache folder is chosen: it is what Modo did here."""
    return Path(os.environ.get('LOCALAPPDATA', tempfile.gettempdir())) / 'MoonRayForModo'


def _named(scene):
    return os.path.normcase(os.path.abspath(scene)) if scene else ''


def notes(adapter):
    """The scenes this adapter's reading of was not finished, and when: {scene file, '' for one never saved: date and time}."""
    try:
        held = json.loads((_folder() / NOTES).read_text(encoding='utf-8'))
        return {str(scene): str(when) for scene, when in held['scenes'].items()} if held['adapter'] == adapter else {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def note(adapter, scene):
    """Bear in mind that Modo did not finish reading this scene's meshes."""
    scenes = notes(adapter)
    scenes[_named(scene)] = time.strftime('%Y-%m-%d %H:%M')
    path = _folder() / NOTES
    mine = path.with_suffix('.%d' % os.getpid())
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        mine.write_text(json.dumps({'adapter': adapter, 'scenes': scenes}, indent=1), encoding='utf-8')
        os.replace(str(mine), str(path))
    except OSError:
        pass


def _look():
    """Note the readings left by Modos that are gone."""
    for path in _folder().glob(MARKS % '*'):
        mine = path.with_suffix('.%d' % os.getpid())
        try:
            os.replace(str(path), str(mine))    # refused while the Modo that reads has it open
            text = mine.read_text(encoding='utf-8')
            mine.unlink()
            held = json.loads(text) if text else None
        except (OSError, ValueError):
            continue
        if isinstance(held, dict) and 'adapter' in held:
            note(held['adapter'], held.get('scene') or '')


def refused(adapter, scene):
    """Why this scene's meshes are not to be read on several threads; '' where they are."""
    asked = os.environ.get('MOONRAY_MODO_STRAIGHT_MESHES', '').strip()
    if asked == '1':
        return ''
    if asked == '0':
        return 'switched off by MOONRAY_MODO_STRAIGHT_MESHES'
    _look()
    scenes = notes(adapter)
    if _named(scene) in scenes:
        return 'Modo did not finish reading this scene so on %s' % scenes[_named(scene)]
    if len(scenes) >= ENOUGH:
        return 'Modo did not finish reading %d scenes so, the last on %s' % (len(scenes), max(scenes.values()))
    return ''


@contextlib.contextmanager
def under_way(adapter, scene):
    """For as long as this scene's meshes are read on several threads. An OSError out of it is noted at once: it is how
    ctypes tells that Modo's own code failed on this thread (an access violation), where Modo lives on."""
    stream = path = None
    try:
        _folder().mkdir(parents=True, exist_ok=True)
        path = _folder() / (MARKS % os.getpid())
        stream = open(str(path), 'w', encoding='utf-8')
        stream.write(json.dumps({'adapter': adapter, 'scene': _named(scene)}))
        stream.flush()
    except OSError:
        pass        # nothing will be known of it, and the meshes are read all the same
    try:
        yield
    except OSError:
        note(adapter, scene)
        raise
    finally:
        if stream is not None:
            try:
                stream.seek(0)
                stream.truncate()
                stream.close()
                path.unlink()
            except OSError:
                pass

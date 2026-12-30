# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Scenes closing, told to whoever holds an item of one (the graph editor, docked or not). An item of a closed scene
still answers as if it were there (its id, its name; ids are the same from one scene to the next), and a value written
to it crashed Modo; so the editor lets go of its material when its scene is destroyed.

LISTENERS are called with the key of the scene destroyed (key()), or None where it could not be told.

ITEM_LISTENERS are called with (ident, scene key) of each item about to be deleted: a graph editor open on a material
that was deleted went on reading and writing it (its preview, its timers) and Modo crashed, where the editor should
close (watch_items).

identity() tells one scene from every other this Modo has had, open or closed (the user, 2026-12-22: "if a scene is
different but shares the same name, the scene loaded in the session should have a unique identifier").

as_opened() tells whether the scene stands as Modo opened it, where Modo's own count of changes says otherwise. A step of
the kit's own in it (own_step) is no edit."""
import contextlib

import lx
import lxifc

LISTENERS = []
ITEM_LISTENERS = []
_held = {}
# The identity given each scene object (by key), and the last one given: a scene's is let go of as it is destroyed, or
# as another scene is made at its address.
_named = {}
_made = [0]
# The file each open scene is in, as Modo last told of it (_saved_as).
_files = {}
# The scene Modo opened last, until it is edited (as_opened): its key; whether Modo has told of a tag of its render item, as
# it does once while it opens a scene; and the changes Modo counted in it once it was open (None until they are asked).
_opened = {}


def key(scene):
    """What tells one scene from another while both are open: the address of its scene object."""
    try:
        return lx.object.Scene(scene).__peekobj__()
    except Exception:
        return None


def key_of_item(item):
    """The key of the scene an item is in; None where it cannot be told."""
    try:
        return key(lx.object.Item(item).Context())
    except Exception:
        return None


def _changes():
    """The changes Modo counts in the open scene since it was opened or saved."""
    return int(lx.eval1('query sceneservice scene.changed ? current'))


def _count():
    """Note the changes counted in the scene just opened, where it is the one open and they were not noted yet."""
    try:
        import modo
        if _opened and _opened['changes'] is None and key(modo.Scene().scene) == _opened['key']:
            _opened['changes'] = _changes()
    except Exception:
        _opened.clear()


def _count_later(delay=0):
    """_count once the command that opens the scene is over, before anyone can edit it: a change told to no listener is then
    known by the count. That command runs Qt's timers while it still reads the scene (its progress window)."""
    try:
        from PySide2 import QtCore
        if QtCore.QCoreApplication.instance() is not None:
            QtCore.QTimer.singleShot(delay, _count_when_open)
    except Exception:
        pass


def _count_when_open():
    from .host import command_running
    if _opened and _opened['changes'] is None and command_running():
        _count_later(50)
    else:
        _count()


def _edited(*args):
    _opened.clear()


def _saved_as(scene):
    """A scene saved under another name takes along what is noted beside its file for its next opening (read_ahead.carry)."""
    from . import disk_work, read_ahead
    told, now = key(scene), lx.object.Scene(scene).Filename() or ''
    before, _files[told] = _files.get(told), now
    if before and now and before != now:
        disk_work.later(read_ahead.carry, before, now)


class _Listener(lxifc.SceneItemListener):
    def sil_SceneCreate(self, scene):
        # A scene made where one was destroyed is another scene: nothing named at its address is its.
        _named.pop(key(scene), None)
        _opened.clear()
        _opened.update(key=key(scene), tagged=False, changes=None)
        _count_later()

    def sil_SceneFilename(self, scene, *args):
        # Told as a scene is opened and saved, and at its first edit too, its title then marked: no edit.
        try:
            _saved_as(scene)
        except Exception:
            pass

    def sil_ItemTag(self, item, *args):
        # Modo tags a scene's render item as it opens it.
        if _opened and _opened['changes'] is None and not _opened['tagged']:
            _opened['tagged'] = True
        else:
            _opened.clear()

    def sil_SceneDestroy(self, scene):
        told = key(scene)
        _named.pop(told, None)
        _files.pop(told, None)
        if _opened.get('key') == told:
            _opened.clear()
        for listener in list(LISTENERS):
            try:
                listener(told)
            except Exception:
                pass

    def sil_ItemRemove(self, item):
        _opened.clear()
        # Told before the item goes, while it still answers: who holds it lets go now, not after.
        if not ITEM_LISTENERS:
            return
        try:
            held = lx.object.Item(item)
            ident = held.Ident()
            told = key(held.Context())
        except Exception:
            return
        for listener in list(ITEM_LISTENERS):
            try:
                listener(ident, told)
            except Exception:
                pass


# Whatever else Modo tells a listener of is an edit.
for _name in dir(lxifc.SceneItemListener):
    if _name.startswith('sil_') and _name not in vars(_Listener):
        setattr(_Listener, _name, _edited)


def _hold():
    """The one listener Modo is given, added at the first watch; False where it could not be."""
    if 'com' not in _held:
        # One COM object kept for the listener, as Modo's SDK asks (changes.Changes).
        held = _Listener()
        try:
            # Taken out as Modo quits, while Python still stands (quit_release).
            from . import quit_release
            com = quit_release.listen(held)
            _held.update(listener=held, com=com)
        except (RuntimeError, LookupError):
            return False
    return True


def start():
    """Listen from Modo's start on, so that every scene opened is known as it opened (as_opened)."""
    try:
        return _hold()
    except Exception:
        return False


def as_opened():
    """Whether the open scene stands as Modo opened it from its file, for a scene in which Modo counts changes all the same
    (query sceneservice scene.changed): it counted two in a car's scene as it opened it, with nothing edited, and that
    scene's whole reading was never kept by the Scene cache (scene_reading.key). Every edit is told to a listener as this
    module's (tools/probe_cl_edits_told.py); only the time moved is counted and not told, and has the answer be no as well.
    No where the scene was opened before this was listening, or another scene has been opened since."""
    try:
        import modo
        if not _opened or key(modo.Scene().scene) != _opened['key']:
            return False
        _count()
        return bool(_opened) and _opened['changes'] == _changes()
    except Exception:
        return False


@contextlib.contextmanager
def own_step():
    """While the kit does a step of its own in a scene just opened (its Render item given the render settings channels,
    lxserv/moonray_render_settings.py): what Modo tells of it is no edit, and the changes it counts for it are noted once it
    is done. Taken for an edit, it had every scene never saved with those channels read anew each time it was opened (17 s for
    one of 3.3 million faces), whatever reading of it was kept. A scene edited before it stays edited."""
    held = {}
    try:
        if _opened and (_opened['changes'] is None or _opened['changes'] == _changes()):
            held = dict(_opened)
    except Exception:
        pass
    try:
        yield
    finally:
        try:
            import modo
            if held and key(modo.Scene().scene) == held['key']:
                if held['changes'] is not None:
                    held['changes'] = _changes()
                _opened.clear()
                _opened.update(held)
        except Exception:
            _opened.clear()


def identity(scene=None):
    """What tells the scene open in Modo (or scene) from every other scene this Modo has had: a number given it the
    first time it is asked for, kept while it is open, and given no other scene after it. Its name, file and render item
    do not: every new scene's render item is polyRender010, each new scene is Untitled in turn, and the same file opened
    again (or reverted) is another scene of the same name and file (tools/probe_cl_scene_switch.py); nor does the
    address of its scene object alone, which a scene made after another was closed may be given. None where the scene
    cannot be read."""
    try:
        # The listener that lets go of a closed scene's identity (_Listener), added with the first one given.
        _hold()
    except Exception:
        pass
    try:
        if scene is None:
            import modo
            scene = modo.Scene().scene
        told = key(scene)
    except Exception:
        return None
    if told is None:
        return None
    if told not in _named:
        _made[0] += 1
        _named[told] = _made[0]
    return _named[told]


def current():
    """The scene open in Modo: (identity(), its name), (None, '') where it cannot be read."""
    try:
        import modo
        scene = modo.Scene()
        return identity(scene.scene), str(scene.name or '')
    except Exception:
        return None, ''


def watch(listener):
    """Call listener(key) each time a scene is destroyed, until unwatch(listener)."""
    if _hold() and listener not in LISTENERS:
        LISTENERS.append(listener)


def unwatch(listener):
    if listener in LISTENERS:
        LISTENERS.remove(listener)


def watch_items(listener):
    """Call listener(ident, key) for each item about to be deleted, until unwatch_items(listener)."""
    if _hold() and listener not in ITEM_LISTENERS:
        ITEM_LISTENERS.append(listener)


def unwatch_items(listener):
    if listener in ITEM_LISTENERS:
        ITEM_LISTENERS.remove(listener)

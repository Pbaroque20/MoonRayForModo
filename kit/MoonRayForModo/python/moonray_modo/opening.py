# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""While Modo opens a scene: what the first start of a preview would then ask of its file, done on a thread of its own (the
user, 2026-12-24: could a scene's load in Modo be the reading too, "so that on scene load, moonray already picks up from the
first scene load").

Modo reads a scene on one thread, a car's of 374 MB for 37 s, and tells a listener of the scene only at the end of it. But a
command listener is told of scene.open as it begins, with the file's name in it, and the kit's own threads get on meanwhile
(tools/probe_cl_open_told.py). On one of them:

- the scene file's digest is taken, which a kept reading is found by (scene_reading.key);
- so is the digest of the kit's modules that make a reading (scene_reading.reading_code), 1.8 s of a first start on a hard disk;
- the reading kept when this file was last read (scene_reading.last) is read through once, for Windows to hold it in memory by
  the time it is asked for: that car's is 918 MB, six seconds of a hard disk. Modo's own reading of the disk goes before it;
- and then what a renderer read from the disk when it last started on this scene (read_ahead.opened): the parts of its textures
  realtime reads, and what XPU2 noted of its own files (files_note), its program, the tessellations it kept and the lights'
  pictures, 12 s of that car's first start after the machine's.

Nothing waits for any of it: what is not done yet when a start asks for it is done then, as it was before."""
import ctypes
import os

BLOCK = 16 * 1024 * 1024
# What XPU2 noted is read through up to this much together, and no file of more than the second.
NOTED, LARGEST = 3 * 1024 ** 3, 1024 ** 3
# What a file is read at here: the disk's lowest priority (FILE_IO_PRIORITY_HINT_INFO, IoPriorityHintVeryLow).
_PRIORITY_CLASS, _VERY_LOW = 12, 0
_heard = {}
# How many scenes were opened: the work for one goes no further once another is.
_opened = [0]


def listen():
    """Hear of every scene opened, from Modo's start on (lxserv/moonray_entities.py). Quietly not where Modo cannot be listened
    to: a start does the work itself then."""
    if 'com' in _heard:
        return True
    try:
        import lxifc

        class Listener(lxifc.CmdSysListener):
            def cmdsysevent_ExecutePre(self, cmd, type, isSandboxed, isPostCmd):
                if isSandboxed:
                    return
                try:
                    path = named(cmd)
                    if path:
                        ahead(path)
                except Exception:
                    pass
        held = Listener()
        from . import quit_release
        _heard.update(listener=held, com=quit_release.listen(held, names=('scene.open',)))
    except Exception:
        return False
    return True


def named(cmd):
    """The file of the scene a command is about to open, to be worked in; None for another command, or for a scene read into
    the open one (scene.open's mode: import, reference)."""
    import lx
    if lx.object.Command(cmd).Name() != 'scene.open':
        return None
    given, held = {}, lx.object.Attributes(cmd)
    for index in range(held.Count()):
        try:
            given[held.Name(index)] = str(held.GetString(index) or '')
        except Exception:
            continue    # an argument left out
    return (given.get('filename') or None) if given.get('mode', '') in ('', '0', 'normal') else None


def ahead(path):
    """The work for the scene file path, begun on a thread of its own. True where it was."""
    from . import cache_folder
    if not cache_folder.scene_cache() or not os.path.isfile(path):
        return False
    from . import read_ahead
    _opened[0] += 1
    import _thread
    _thread.start_new_thread(_work, (path, _opened[0], read_ahead.turn()))
    return True


def _work(path, turn, told):
    try:
        from . import read_ahead, scene_reading, scene_steps
        from time import perf_counter
        # The scene's file first: Modo is about to read the same bytes.
        digest = scene_reading.file_digest(path)
        scene_reading.reading_code()
        kept = scene_reading.last(path, digest)
        if kept is not None:
            scene_steps.say('Modo opens a scene seen before: reading ahead what its first preview needs', scene_steps.CACHE)
        began = perf_counter()
        many = read_ahead.opened(path, kept, told)
        if many is not None:
            if many:
                scene_steps.say('Read ahead: %s in %.1f s' % (scene_steps.size(many), perf_counter() - began), scene_steps.CACHE)
            return
        # (Without the geometry adapter that reads them: from here, a block at a time, the textures left alone.)
        if kept is not None:
            read_through(kept, lambda: _opened[0] == turn)
        noted_through(path, lambda: _opened[0] == turn)
    except Exception:
        pass    # a start does what is left, and says what is wrong


def files_note(path=None):
    """Where XPU2 notes what its start on a scene read from the disk (XPU2_SESSION_FILES_NOTE, a file a line), for the next
    time that scene is opened: the scene file path's, the open scene's where None. '' where nothing is to be noted: a scene
    never saved, or the Scene cache off."""
    from . import cache_folder, scene_reading
    try:
        if not cache_folder.scene_cache():
            return ''
        if path is None:
            import lx
            path = lx.eval1('query sceneservice scene.file ? current')
        return str(scene_reading._note(path).with_suffix('.files')) if path else ''
    except Exception:
        return ''


def noted_through(path, wanted=lambda: True):
    """What XPU2 noted for the scene file path (files_note), read through in the order noted. How many bytes were."""
    note = files_note(path)
    if not note or not os.path.isfile(note):
        return 0
    with open(note, 'r', encoding='utf-8', errors='replace') as stream:
        files = stream.read().splitlines()
    done = 0
    for file in files:
        try:
            if wanted() and file and done + os.path.getsize(file) <= NOTED and os.path.getsize(file) <= LARGEST:
                done += read_through(file, wanted)
        except (OSError, ValueError):
            continue    # gone since
    return done


def read_through(path, wanted=lambda: True):
    """A file read to its end and let go of, so that Windows holds it in memory, for as long as it is wanted; not where the
    memory free is less than three times its size. How many bytes were read."""
    from .fur_native import free_memory
    size, free = os.path.getsize(path), free_memory()
    if not size or (free is not None and free < 3 * size):
        return 0
    block, done = bytearray(min(BLOCK, size)), 0
    with open(path, 'rb', buffering=0) as stream:
        _behind(stream)
        while wanted():
            count = stream.readinto(block)
            if not count:
                break
            done += count
    return done


def _behind(stream):
    """Have what is read of a file come after everything else asked of its disk. (The file's priority, not the thread's: a
    thread of the lowest priority would keep Modo waiting for Python's lock whenever it held it.)"""
    try:
        import msvcrt
        hint = ctypes.c_int(_VERY_LOW)
        ctypes.windll.kernel32.SetFileInformationByHandle(ctypes.c_void_p(msvcrt.get_osfhandle(stream.fileno())), _PRIORITY_CLASS,
                                                          ctypes.byref(hint), ctypes.sizeof(hint))
    except (AttributeError, ImportError, OSError, ValueError):
        pass

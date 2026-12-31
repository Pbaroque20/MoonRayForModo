# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What a renderer's start on a scene reads from the disk, read into Windows' memory before it asks (the user, 2026-12-30: "yes start
on reading textures ahead").

Once Windows has a scene's files in memory a start takes no time over them to speak of. After a restart of the computer they come
from the disk, and a hard disk has to look for every piece: with Sponza, 2.5 GB of textures, realtime's first picture took 41 s
where it takes 7 now, as long as with everything in memory. The textures were the most of it, opened one after another at a quarter
of a second each and then read in small pieces; next came XPU2's compiled programs, which the graphics driver keeps in one file
with those of every release before.

So what a start reads is noted beside the scene file's other notes: its textures by the kit whenever a renderer is started on it
(started: MoonRay's session, XPU2's, or MoonLightIPR's with the images and meshes made for it), its own files by XPU2
(opening.files_note).
While Modo opens that scene the next time (opening.py) they are read in the order of what they save (opened), each no further than a
start needs, and what a render may want besides at the end. A renderer started before that is done, or on a scene with nothing
noted, has what it waits for read beside it, no longer behind everything else the disk is asked for.

The reading is the geometry adapter's (native-modo/read_ahead.cpp), which says how; without it nothing is read ahead but what 0.6.6
did (opening.py). MOONRAY_MODO_READ_AHEAD=0 has none read, for comparisons."""
import array
import ctypes
import os
import re
import threading
import time
from pathlib import Path

# How much of a file is read: of a texture its sizes of at most so many pixels, but for those of at most so many, read before. 1024 is
# realtime's largest (XPU2_SESSION_RT_TEXTURE_SIDE); a render may want the REST. (Of the driver's program cache only the programs used
# lately are read, whatever is asked; the adapter knows it by its content.)
WHOLE, ENDS, REST = (0, 0), (1024, 0), ((2048, 1024), (0, 2048))
HEAD = (-1, 0)      # its first bytes alone
# No more than this is read for a scene, nor more than a third of the memory free.
MOST = 6 * 1024 ** 3
# How many files are read at once where a renderer waits for them: a drive without a head to move gives more so, a hard disk no less.
HANDS = 4
# A text longer than this has its meshes in it as numbers, and is not looked through.
TEXT = 64 * 1024 ** 2
# The words an attribute is given in a scene's text, and those of one that names a picture (texture, positive_x_texture). No file's
# name has a quote in it.
_WORDS, _PICTURE = re.compile(r'"\] = "([^"\n]+)"'), re.compile(r'texture"\] = "([^"\n]+)"')
# What tells the reader to stop, and how far it came: there is one at a time (turn).
_TOLD = [(ctypes.c_int * 2)(0, 0)]
_ONE = threading.Lock()
# What was read, (file, how much of it), and when: not gone over again for so many seconds, in which Windows has it still.
_READ, AGAIN = {}, 600.0


def _reader():
    """The adapter's reader, or None: no adapter, an older one, or none wanted."""
    if os.environ.get('MOONRAY_MODO_READ_AHEAD') == '0':
        return None
    from . import rows
    found = getattr(rows._native(), 'MR_read_ahead', None)
    if found is not None and found.argtypes is None:
        found.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_longlong, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
        found.restype = ctypes.c_longlong
    return found


def turn():
    """Who reads from now on: whoever read before stops. What is given is asked for by read, and set by the next."""
    _TOLD[0][0] = 1
    _TOLD[0] = (ctypes.c_int * 2)(0, 0)
    return _TOLD[0]


def read(parts, told, low=True):
    """Files read through in turn, [(file, how much of it: WHOLE, ENDS or one of REST)], in one call, until told to stop (turn) and
    while there is room, but for what was read a moment ago: behind everything else their disk is asked for (low), or as what
    somebody waits for. How many bytes were read; None where there is no reader."""
    from .fur_native import free_memory
    work = _reader()
    if work is None:
        return None
    with _ONE:      # (who read before has been told to stop, and leaves within a megabyte)
        now = time.monotonic()
        parts = [part for part in parts if part[0] and '\n' not in part[0] and now - _READ.get(part, -AGAIN) >= AGAIN]
        if not parts or told[0]:
            return 0
        free = free_memory()
        names, sides = ''.join(file + '\n' for file, _ in parts), array.array('i', [v for _, much in parts for v in much])
        done = work(names, sides.buffer_info()[0], MOST if free is None else min(MOST, free // 3), 1 if low else HANDS, int(low), ctypes.addressof(told))
        _READ.update(dict.fromkeys(parts[:told[1]], time.monotonic()))
    return done


def _plain(told):
    """A string as the scene's text has it (rdla._string), read back: its backslashes, and the bytes of other letters."""
    return re.sub(rb'\\(\d{3}|.)', lambda found: bytes([int(found.group(1))]) if len(found.group(1)) == 3 else found.group(1),
                  told.encode('utf-8')).decode('utf-8')


def named(text):
    """The texture files a scene's text names, each once, a <UDIM> set as the tiles there are."""
    from .textures import _source_tiles
    found = {}
    if len(text) > TEXT:
        return []
    for told in dict.fromkeys([words for words in _WORDS.findall(text) if words.endswith('.tx')] + _PICTURE.findall(text)):
        path = _plain(told)
        if '<UDIM>' not in path:
            found[path] = True
            continue
        try:
            found.update((str(tile), True) for _, tile in sorted(_source_tiles(Path(path)).items()))
        except OSError:
            continue
    return list(found)


def note(path=None):
    """Where the textures of the scene file path are noted, a file a line: the open scene's where None. '' where nothing is to be
    noted (opening.files_note)."""
    from .opening import files_note
    found = files_note(path)
    return str(Path(found).with_suffix('.textures')) if found else ''


def lines(held):
    """The files a note names; none where there is no such note."""
    try:
        with open(held, 'r', encoding='utf-8', errors='replace') as stream:
            return [line for line in stream.read().splitlines() if line]
    except (OSError, ValueError):
        return []


def _keep(held, files):
    """The note written, where it says something else by now."""
    text = ''.join(file + '\n' for file in files).encode('utf-8')
    path = Path(held)
    try:
        if path.is_file() and path.read_bytes() == text:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        staged = path.with_name(path.name + '.tmp')
        staged.write_bytes(text)
        os.replace(str(staged), str(path))
    except OSError:
        pass


def _cache(file):
    """Whether a file is a graphics driver's program cache."""
    return file.lower().endswith('.db')


def _needed(textures, own):
    """What a start on a scene waits for, in the order of what each second of reading saves it: the programs, a few long runs of the
    driver's file; what realtime reads of the textures; and own, what XPU2 noted of its files, as it noted them. Where MoonLightIPR
    was started last, its files, with its programs among them, all come first."""
    programs = [file for file in textures if _cache(file)] or [file for file in own if _cache(file)]
    parts = [(file, WHOLE) for file in programs]
    for file in textures:
        if file.endswith(('.tga', '.pfm')) and os.path.isfile(file + '.mlt'):
            # Its session keeps an image made ready for the card beside it, and reads that, and the size out of the image itself.
            parts += [(file, HEAD), (file + '.mlt', WHOLE)] + ([(file + '.2.mlt', WHOLE)] if os.path.isfile(file + '.2.mlt') else [])
        elif not _cache(file):
            parts.append((file, ENDS))
    return list(dict.fromkeys(parts + [(file, WHOLE) for file in sorted(own, key=lambda file: not _cache(file))]))


def _besides(textures):
    """What a render may want of the textures besides."""
    return [(file, much) for much in REST for file in textures if file.lower().endswith('.tx')]


def opened(path, kept, told):
    """While Modo opens the scene file path: its kept reading first, which a preview's start waits for before anything else, then what
    was noted of its last start. How many bytes were read; None where there is no reader."""
    from .opening import files_note
    textures = lines(note(path))
    return read([(kept, WHOLE)] + _needed(textures, lines(files_note(path))) + _besides(textures), told)


def started(text='', files=(), own=False):
    """A renderer is being started on the open scene: the textures its text names (or files) noted for the next time the scene is
    opened, and what the renderer waits for read now, on a thread of its own; own: what XPU2 noted of its files too, but for the
    program's, which it has begun to load. Asked on Modo's thread, which waits for none of it."""
    from .opening import files_note
    held, told, noted = note(), turn(), files_note() if own else ''

    def work():
        try:
            found = list(files) or named(text)
            # (A scene started without its materials, as clay, names none: what is noted of it stands.)
            if held and found:
                _keep(held, found)
            read(_needed(found, [file for file in lines(noted) if not file.lower().endswith(('.exe', '.dll', '.proxy', '.ptx'))]), told, low=False)
            read(_besides(found), told)
        except Exception:
            pass    # the renderer reads them itself, and says what is wrong
    threading.Thread(target=work, name='MoonRay reads ahead', daemon=True).start()


def carry(old, new):
    """A scene saved under another name: what is noted for the file it was goes along to the one it is now, where nothing is noted for
    that yet (this module's note, and opening.files_note's)."""
    import shutil
    from .opening import files_note
    for where in (note, files_note):
        source, target = where(old), where(new)
        try:
            if source and target and source != target and os.path.isfile(source) and not os.path.exists(target):
                shutil.copyfile(source, target)
        except OSError:
            pass

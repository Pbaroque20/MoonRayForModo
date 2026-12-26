# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's own thread kept from waiting for the disk.

A look at a file (is it there, how large, how new) takes no time anyone can see on a quiet disk, and a tenth to a third of a
second on a busy one: a hard disk being scanned, defragmented or copied to. An edit of a material made some fifty of them on
Modo's thread and each picture four or five more, so that Modo stood still for ten seconds an edit beside Windows' own Defrag,
where it takes 0.16 s with the disk free (2026-12-26). So what was found of the runtime's own files stands, and is looked at
again on the thread here every few seconds (known); what a scene's last reading found of its textures is taken as it was
(textures.known_files), a thread watching those files (panel._assets_signed); and what only has to be done some time, a file no
longer needed deleted or a line written to a log, is done on the thread here as well (later, remove)."""
import json
import os
import queue
import threading
import time
from pathlib import Path

# How long what was found stands before it is looked at again (seconds).
FRESH = 5.0
_known = {}
_work = queue.SimpleQueue()
_worker = None


def known(key, find):
    """What find() finds, as it was at the last look: after FRESH seconds it is looked for again on the thread here, the answer
    before standing until then. What is not found (False, nothing) is looked for at each asking."""
    held = _known.get(key)
    if held is None:
        found = find()
        if found:
            _known[key] = (time.monotonic(), found)
        return found
    if time.monotonic() - held[0] >= FRESH:
        _known[key] = (time.monotonic(), held[1])
        later(_look_again, key, find)
    return held[1]


def _look_again(key, find):
    try:
        found = find()
    except Exception:
        found = None
    if found:
        _known[key] = (time.monotonic(), found)
    else:
        _known.pop(key, None)


def there(path):
    """Whether a file of the runtime is there."""
    return known(('there', str(path)), Path(path).is_file)


def record(path):
    """What a JSON file of the runtime says (modo-session.json); {} where it cannot be read."""
    def read():
        try:
            said = json.loads(Path(path).read_text(encoding='utf-8'))
        except (OSError, ValueError, TypeError):
            return {}
        return said if isinstance(said, dict) else {}
    return known(('record', str(path)), read)


def _run():
    while True:
        do, asked = _work.get()
        try:
            do(*asked)
        except Exception:
            pass


def later(do, *asked):
    """Has this done soon, on a thread of its own, in the order asked for. Nobody waits for it, and what goes wrong is let go."""
    global _worker
    _work.put((do, asked))
    if _worker is None or not _worker.is_alive():
        _worker = threading.Thread(target=_run, name='MoonRay disk work', daemon=True)
        _worker.start()


def settled(seconds=10):
    """Waits until what was asked for so far is done (the tests)."""
    done = threading.Event()
    later(done.set)
    return done.wait(seconds)


def _remove(paths):
    for path in paths:
        try:
            os.unlink(str(path))
        except OSError:
            pass


def remove(*paths):
    """Files no longer needed deleted, soon."""
    later(_remove, paths)

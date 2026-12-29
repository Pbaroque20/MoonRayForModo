# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Answers about a runtime that take long to come by and hold for as long as some files stay as they are: whether its
DLLs write more than one Cryptomatte in a render (native.supports_crypto_categories, 200 MB read: up to 1.35 s),
and whether XPU2's shaders are compiled (native.xpu2_shaders_state, its program started to say so: 0.4 to 0.65 s). Both
were asked on Modo's own thread as the first realtime preview of every Modo came on. Kept by those files' sizes and
times, from one Modo to the next, in the kit's folder under LOCALAPPDATA; asked again where any of the files changed."""
import json
import os
import tempfile
import threading
from pathlib import Path

# The most answers kept: a runtime's each, the newest.
KEPT = 32
_lock = threading.Lock()
_asking = {}
_held = {}


def _file():
    return Path(os.environ.get('LOCALAPPDATA', tempfile.gettempdir())) / 'MoonRayForModo' / 'answers.json'


def stamp(files, *more):
    """What an answer hangs on, as text: each file's path, size and time ('-' for one that is not there), and more."""
    said = []
    for path in files:
        try:
            held = os.stat(str(path))
            said.append('%s|%d|%d' % (path, held.st_size, held.st_mtime_ns))
        except OSError:
            said.append('%s|-' % path)
    return '\n'.join(said + [str(value) for value in more])


def _read():
    try:
        held = json.loads(_file().read_text(encoding='utf-8'))
        return {name: entry for name, entry in held.items() if isinstance(entry, list) and len(entry) == 2} if isinstance(held, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(name, entry):
    held = _read()
    held.pop(name, None)
    held[name] = entry
    while len(held) > KEPT:
        held.pop(next(iter(held)))
    path = _file()
    staged = path.with_name('answers.%d.tmp' % os.getpid())
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        staged.write_text(json.dumps(held), encoding='utf-8')
        os.replace(str(staged), str(path))
    except OSError:
        try:
            staged.unlink()
        except OSError:
            pass


def kept(name, stamped):
    """The answer kept under name for this stamp; None where there is none."""
    entry = _held.get(name)
    if entry is None or entry[0] != stamped:
        entry = _read().get(name)
    return entry[1] if entry is not None and entry[0] == stamped else None


def keep(name, stamped, answer):
    """An answer come by in another way, kept as if it had been asked for."""
    _held[name] = [stamped, answer]
    _write(name, _held[name])


def ask(name, stamped, make, lasting=lambda answer: True):
    """The answer kept under name for this stamp; else make()'s, kept where lasting(answer) says it holds. Asked by two
    threads at once, one makes it and the other waits for it."""
    with _lock:
        turn = _asking.setdefault(name, threading.Lock())
    with turn:
        entry = _held.get(name)
        if entry is None or entry[0] != stamped:
            entry = _read().get(name)
        if entry is not None and entry[0] == stamped:
            _held[name] = entry
            return entry[1]
        answer = make()
        if lasting(answer):
            _held[name] = [stamped, answer]
            _write(name, _held[name])
        else:
            _held.pop(name, None)
        return answer

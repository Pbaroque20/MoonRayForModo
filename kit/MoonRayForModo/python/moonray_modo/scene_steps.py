# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What MoonRay is at while Modo waits for a scene to be read, a line each in the MoonRay Terminal: the step as it begins, and at the end how long it all
took and which steps took most of it.

A whole scene is read on Modo's own thread, which holds still meanwhile, half a minute for a heavy one, and only the preview's status line said so. (The user,
2027-01-01: "i wonder if it's possible to be clear what it's doing", and of a progress box of Modo's that said it: "it's better to have those box indications in
the terminal, but the macro script could be left as is".) The Terminal's window, where it is open, is drawn anew with each line, as no timer comes round
meanwhile.

Edits, which read little, say nothing. And what goes on beside Modo for a scene is said as well: that it is compressed and kept once it was read, and read
ahead while Modo opens it."""
import os
import time
from contextlib import contextmanager

from . import terminal

SOURCE, CACHE = 'Scene', 'Scene cache'
# A step that took so long is named at the end with its time, in seconds.
LONG = .2
_UNDER_WAY = []     # the reading under way: its clock, and [(a step's name, when it began)]


def say(text, source=SOURCE):
    terminal.note(source, text)
    terminal.drawn_now()


def size(count):
    """A number of bytes as it is said."""
    return '%.1f GB' % (count / 1e9) if count >= 1e9 else '%.0f MB' % (count / 1e6) if count >= 1e6 else '%.0f KB' % (count / 1e3)


@contextmanager
def reading(wanted=True, clock=time.perf_counter):
    """The whole of a scene read from Modo. Within another it is a part of that."""
    if not wanted or _UNDER_WAY:
        yield
        return
    began, steps = clock(), []
    _UNDER_WAY.append((clock, steps))
    try:
        yield
    except BaseException:
        say('Not read to its end, after %.1f s' % (clock() - began))
        raise
    else:
        over = clock()
        took = [(name, after - at) for (name, at), after in zip(steps, [at for _, at in steps[1:]] + [over])]
        long = ', '.join('%s %.1f s' % (name[:1].lower() + name[1:], seconds) for name, seconds in took if seconds >= LONG)
        say('Scene read in %.1f s%s' % (over - began, ' (%s)' % long if long else ''))
    finally:
        _UNDER_WAY.clear()


def step(name, more=''):
    """What comes next of it. more: what there is to say of this one, for its own line alone (how many meshes)."""
    if _UNDER_WAY:
        clock, steps = _UNDER_WAY[-1]
        steps.append((name, clock()))
        say(name + more)


def further(text):
    """How far that step is."""
    if _UNDER_WAY:
        say(text)


def kept(what, write):
    """Something of a scene just read is compressed and written to the cache folder (write, which gives its file), beside Modo."""
    from . import cache_folder
    if not cache_folder.scene_cache():
        write()         # (which keeps nothing then)
        return
    say('Compressing %s, for a quicker start the next time' % what, CACHE)
    began = time.perf_counter()
    try:
        many = os.path.getsize(write())
    except (OSError, TypeError):        # (no file: the folder cannot be written to)
        say('%s%s could not be kept' % (what[:1].upper(), what[1:]), CACHE)
        return
    say('%s%s: %s kept, %.1f s' % (what[:1].upper(), what[1:], size(many), time.perf_counter() - began), CACHE)

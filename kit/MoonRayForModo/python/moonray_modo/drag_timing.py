# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Where a followed drag's time goes in the kit, said in its report once the mouse is let go (panel._drag_note; the user,
2026-11-22: "add per-step timings to the Render Log: the viewport check, writing the step, sending it, and receiving and
drawing each picture"). Each part's times are gathered while a drag is followed and summed up as its count, median and
most; nothing is kept between drags, and nothing is gathered while none is followed."""
import time

_on = False
_times = {}

# The parts, in the order they happen, as the report names them.
PARTS = (('move', 'Modo handed the next move of the mouse'),
         ('look', 'the viewport looked at'),
         ('step', 'the step made'),
         ('send', 'handed to the renderer'),
         ('dispatch', 'sent to the session'),
         ('pack_wait', 'a step waiting for its packing to begin'),
         ('pack', 'a step packed'),
         ('pack_handover', 'a packed step waiting to be sent'),
         ('apply', 'a step sent until the session applied it'),
         ('read', 'a picture read'),
         ('ready', 'a picture read to ready to draw'),
         ('queued', 'of that, a picture waiting for its conversion'),
         ('to_start', 'of the wait, until the display chose what to show'),
         ('in_start', 'of the wait, from that choice to the conversion'),
         ('convert', 'of that, its conversion'),
         ('handover', 'of that, the converted picture waiting for Modo'),
         ('draw', 'a picture drawn'))


def logging():
    """Whether a drag is being timed now."""
    return _on


def log(text):
    """A line in the drag log (test-results/drag-report.log, where the plugin's source folder is on this machine)."""
    from . import disk_work
    disk_work.later(_written, time.strftime('%H:%M:%S ') + text + '\n')


def _written(line):
    from pathlib import Path
    folder = Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results')
    if folder.is_dir():
        with open(folder / 'drag-report.log', 'a', encoding='utf-8') as stream:
            stream.write(line)


def begin():
    global _on
    _on = True
    _times.clear()


def add(part, seconds):
    if _on:
        _times.setdefault(part, []).append(seconds * 1000.0)


def now():
    return time.perf_counter()


def end():
    """The drag's summary (empty where nothing was timed), and the gathering stopped."""
    global _on
    _on = False
    said = []
    for key, words in PARTS:
        values = sorted(_times.get(key) or [])
        if values:
            said.append('%s %d times, median %.1f ms, most %.1f ms' % (words, len(values), values[len(values) // 2], values[-1]))
    _times.clear()
    return '; '.join(said)

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The display transform as a table for MoonLightIPR's session to draw a followed drag's pictures through
(moonlightipr/session/display_lut.h): they then come ready to draw, shown without being converted, one turn of Modo's
event loop a picture instead of two (the user's drags of 2026-12-16 took about 105 ms a picture, the conversion itself 25).

The table is the kit's own display processor's answer for a lattice of colours, so at its points it is the transform
itself; between them the session interpolates. A picture at rest is still converted whole. Made once for each display
setting and kept in the cache folder.

File: "MLT1", the lattice's size n (uint32), the shaper's k and top (floats), then n^3 RGBA bytes, red fastest; a value v
is looked up at log2(1 + k v) / log2(1 + k top)."""
import hashlib
import json
import math
import struct
from array import array
from pathlib import Path

SIZE = 33        # 35,937 colours
SHAPER_K = 64.0  # the darks' share of the lattice
TOP = 64.0       # the brightest value the table reaches; brighter is drawn as this


def lattice_value(i, n=SIZE):
    """The linear value at lattice step i (0 to n - 1)."""
    span = math.log2(1.0 + SHAPER_K * TOP)
    return (2.0 ** (span * i / (n - 1)) - 1.0) / SHAPER_K


def lattice(n=SIZE):
    """The lattice as a picture of n x n columns and n rows (three floats a pixel) laid so that the display processor,
    which takes rows bottom to top, gives back the table in its file's order: row b, column r + g n."""
    values = [lattice_value(i, n) for i in range(n)]
    pixels = array('f')
    for row in range(n):
        b = values[n - 1 - row]
        for g in range(n):
            for r in range(n):
                pixels.extend((values[r], values[g], b))
    return pixels.tobytes(), n * n, n


def path_for(display, runtime, folder):
    """The table's file for this display setting and processor (made where it is not there yet: table())."""
    from . import display_stream
    args, signature = display_stream.command('beauty', display, runtime)
    helper = Path(runtime) / 'modo_display_stream.exe'
    stat = helper.stat()
    key = json.dumps([list(args[1:]), repr(signature[1]), stat.st_size, stat.st_mtime_ns, SIZE, SHAPER_K, TOP])
    return Path(folder) / ('display-table-%s.mlt' % hashlib.sha256(key.encode('utf-8')).hexdigest()[:24])


def there(target):
    """Whether a table is in its file, whole."""
    return target.is_file() and target.stat().st_size == 16 + SIZE ** 3 * 4


def keep(target, data):
    """The display processor's answer for the lattice put in the table's file, which is returned; None where it is no such answer."""
    if len(data) != SIZE ** 3 * 4:
        return None
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_suffix('.part')
    staged.write_bytes(b'MLT1' + struct.pack('<Iff', SIZE, SHAPER_K, TOP) + data)
    staged.replace(target)
    return target


def table(display, runtime, folder):
    """The table's file for this display setting, made by the display processor once; None where it cannot be made."""
    try:
        target = path_for(display, runtime, folder)
        if there(target):
            return target
        from . import display_stream
        pixels, width, height = lattice()
        return keep(target, display_stream.convert(pixels, width, height, 'beauty', display, runtime)[0])
    except Exception:
        return None

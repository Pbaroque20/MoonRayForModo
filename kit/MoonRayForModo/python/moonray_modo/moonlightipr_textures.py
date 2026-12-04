# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR's Texture Manager: how large each image is given to MoonLightIPR's realtime preview.

Realtime gives every image at most 1024 pixels on its longer side (moonlightipr_materials.MAX_TEXTURE_SIDE), which keeps the
graphics card's memory and reads low and looks right at realtime's sizes; a close-up of a large texture showed it soft (a
tester's creature, 2026-12-01). The manager lets chosen textures go past it, and the scene's default be sized to the preview:

    Default         the scene's default for all textures: 1024, or Fit to preview
    Fit to preview  the next power of two at least as wide as the preview, from 1024 to 4096
    2048, 4096      that many pixels on the longer side
    Full            the image as it is
    On demand       as large as the camera reads it: MoonLightIPR notes, for each image, the most texels across that a
                    camera ray's footprint asks for (the session's DEMAND), and the image is given at the next power of
                    two at least that, from 1024 up to its full size; only ever larger, while the scene is open

Kept with the scene (the Render item's MoonRay settings, moonlightipr.texture_sizes and moonlightipr.texture_default), each
texture by its file, a UDIM set's tiles together. A Render and Render Animation give every image at its full size, as before.
"""
import re
from pathlib import Path

DEFAULT, FIT, FULL, DEMAND = 'default', 'fit', 'full', 'demand'
# (value stored, label), in the order the manager offers them.
SIZES = ((DEFAULT, 'Default'), (FIT, 'Fit to preview'), (DEMAND, 'On demand'), (2048, '2048'), (4096, '4096'), (FULL, 'Full'))
DEFAULTS = ((1024, '1024'), (FIT, 'Fit to preview'), (DEMAND, 'On demand'))
# On demand's largest: an image larger than this is given at it (its own size where smaller: converting never enlarges).
DEMAND_MOST = 16384
FIT_LEAST, FIT_MOST = 1024, 4096
UDIM = re.compile(r'(?<=[._])(1\d{3})(?=\.[^.]+$)')

# What the camera has read each image at, by its key, while the scene has been open (the most of each DEMAND): On demand's
# sizes. And which texture each of the session's demand slots is, for the scene last packed (note_slot).
DEMANDED = {}
SLOTS = {'images': {}, 'runs': {}, 'count': 0}
# The scene's Texture Manager settings as last packed, for whether a demand asks for a texture larger than it was given.
LAST = {'settings': None, 'width': 0, 'side': 1024}

# The textures MoonLightIPR's last realtime scene used (key -> {'paths': [...], 'side': its size then}), filled as the
# scene is packed (moonlightipr_materials.Compiler.texture): what the manager lists.
USED = {}


def texture_key(path):
    """One name for an image file and the tiles of its UDIM set: the path, its tile number as <UDIM>, / slashes, case kept."""
    text = str(Path(path)).replace('\\', '/')
    return UDIM.sub('<UDIM>', text)


def fit_side(preview_width):
    """Fit to preview: the next power of two at least the preview's width, from 1024 to 4096."""
    side = FIT_LEAST
    while side < int(preview_width or 0) and side < FIT_MOST:
        side *= 2
    return side


def demand_side(key, realtime_side):
    """On demand: the next power of two at least what the camera read the image at (DEMANDED), from realtime_side up to
    DEMAND_MOST."""
    need = int(DEMANDED.get(key, 0) or 0)
    side = max(int(realtime_side or 0), 1)
    while side < need and side < DEMAND_MOST:
        side *= 2
    return side


def resolve(choice, preview_width, realtime_side, key=None):
    """The longer side a texture is given at for a choice: 0 for its full size."""
    if choice == FULL:
        return 0
    if choice == DEMAND:
        return demand_side(key, realtime_side)
    if choice == FIT:
        return max(realtime_side, fit_side(preview_width))
    if isinstance(choice, (int, float)) and choice > 0:
        return max(realtime_side, int(choice))
    return realtime_side


def chooser(settings, preview_width, realtime_side):
    """A function from an image's path to the side it is given at, by the scene's settings (moonlightipr's texture_sizes
    and texture_default) and the preview's width; realtime_side 0 (a Render's) gives every image at its full size."""
    if not realtime_side:
        return lambda path: 0
    sizes = dict((settings or {}).get('texture_sizes') or {})
    default = (settings or {}).get('texture_default', 1024)
    LAST.update(settings=settings, width=preview_width, side=realtime_side)

    def side(path):
        key = texture_key(path)
        choice = sizes.get(key, DEFAULT)
        if choice == DEFAULT:
            choice = default
        return resolve(choice, preview_width, realtime_side, key)
    return side


def choice_of(key, settings=None):
    """A texture's choice by the scene's settings (its own, else the default)."""
    settings = LAST['settings'] if settings is None else settings
    choice = dict((settings or {}).get('texture_sizes') or {}).get(key, DEFAULT)
    return (settings or {}).get('texture_default', 1024) if choice == DEFAULT else choice


def slots_reset():
    SLOTS.update(images={}, runs={}, count=0)


def note_slot(index, path=None, run=None, count=None):
    """A demand slot's texture: an image's (by its index), or a UDIM set's run (by where it starts in the tile list);
    count, the images there are (the UDIM slots come after them)."""
    if path is not None and index is not None:
        SLOTS['images'][int(index)] = texture_key(path)
    if path is not None and run is not None:
        SLOTS['runs'][int(run)] = texture_key(path)
    if count is not None:
        SLOTS['count'] = max(SLOTS['count'], int(count))


def take_demand(values):
    """The session's DEMAND (texels across, a slot each): kept (the most of each texture) as DEMANDED. Returns whether a
    texture set to On demand would now be given larger than it was, so that the scene is to be packed again."""
    images = SLOTS['count']
    grown = False
    for slot, value in enumerate(values):
        if not value:
            continue
        key = SLOTS['images'].get(slot) if slot < images else SLOTS['runs'].get(slot - images)
        if key is None:
            continue
        before = demand_side(key, LAST['side'])
        DEMANDED[key] = max(int(DEMANDED.get(key, 0)), int(value))
        if choice_of(key) == DEMAND and demand_side(key, LAST['side']) > before:
            grown = True
    return grown


def note_used(path, side):
    held = USED.setdefault(texture_key(path), {'paths': [], 'side': side})
    if str(path) not in held['paths']:
        held['paths'].append(str(path))
    held['side'] = side


def memory_bytes(width, height, side, hdr):
    """Roughly what one image takes on the card at a side (0: full): 4 bytes a texel, 16 for floats, a third more for
    its smaller copies."""
    if side and max(width, height) > side:
        scale = side / max(width, height)
        width, height = max(1, round(width * scale)), max(1, round(height * scale))
    return int(width * height * (16 if hdr else 4) * 4 / 3)

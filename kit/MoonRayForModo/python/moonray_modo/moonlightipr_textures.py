"""MoonLightIPR's Texture Manager: how large each image is given to MoonLightIPR's realtime preview.

Realtime gives every image at most 1024 pixels on its longer side (moonlightipr_materials.MAX_TEXTURE_SIDE), which keeps the
graphics card's memory and reads low and looks right at realtime's sizes; a close-up of a large texture showed it soft (a
tester's creature, 2026-12-01). The manager lets chosen textures go past it, and the scene's default be sized to the preview:

    Default         the scene's default for all textures: 1024, or Fit to preview
    Fit to preview  the next power of two at least as wide as the preview, from 1024 to 4096
    2048, 4096      that many pixels on the longer side
    Full            the image as it is

Kept with the scene (the Render item's MoonRay settings, moonlightipr.texture_sizes and moonlightipr.texture_default), each
texture by its file, a UDIM set's tiles together. A Render and Render Animation give every image at its full size, as before.
"""
import re
from pathlib import Path

DEFAULT, FIT, FULL = 'default', 'fit', 'full'
# (value stored, label), in the order the manager offers them.
SIZES = ((DEFAULT, 'Default'), (FIT, 'Fit to preview'), (2048, '2048'), (4096, '4096'), (FULL, 'Full'))
DEFAULTS = ((1024, '1024'), (FIT, 'Fit to preview'))
FIT_LEAST, FIT_MOST = 1024, 4096
UDIM = re.compile(r'(?<=[._])(1\d{3})(?=\.[^.]+$)')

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


def resolve(choice, preview_width, realtime_side):
    """The longer side a texture is given at for a choice: 0 for its full size."""
    if choice == FULL:
        return 0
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

    def side(path):
        choice = sizes.get(texture_key(path), DEFAULT)
        if choice == DEFAULT:
            choice = default
        return resolve(choice, preview_width, realtime_side)
    return side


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

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A film's picture and the view transform.

What a dwVintageFilter makes of the render with a film stock is a finished print: the stock has a contrast, a highlight
roll-off and colours of its own, made for plain sRGB. Shown through ACES as the render is, it had one tone curve on
another: its mid grey 0.8 of a stop darker and its whites flat (measured 2026-12-24). The user, that day: the filter
should bypass the view chosen, for accurate readings, with care taken when compositing.

So a film's buffer is shown, and saved as a picture to look at, in plain sRGB whatever the view (shown). Every other
buffer keeps the view, and an EXR holds the film's own numbers. The compositor works in the render's linear numbers and
its picture is shown through the view, so a film's picture wired into it is first taken back through the view (undone):
to the numbers the view shows as that print. It then adds, blurs and glows as light does beside the render's other
buffers, and looks in the Composite as it does by itself."""
from pathlib import Path
from . import entities
from .display import from_ap1, values

NOT_UNDONE = ('The film looks different in the Composite than by itself: the view chosen cannot be taken back. '
              'Choose ACES or sRGB as the view for one that matches.')


def develops(entity):
    """Whether a display filter develops a film: a dwVintageFilter with a stock (Bypass is the glass alone) and some of
    it mixed in."""
    if entity.get('class') != 'VintageFilter':
        return False
    try:
        return int(entities.value(entity, 'stock') or 0) != 0 and float(entities.value(entity, 'mix')) > 0
    except (TypeError, ValueError):
        return False


def films(snapshot):
    """The buffers of a render that hold a film's picture: those of the display filters that develop one, and of those that
    read such a filter's picture, itself or through others."""
    from .denoised_filters import read_by
    catalog = entities.catalog()
    filters = [entity for entity in (snapshot or {}).get('entities') or []
               if catalog.get(entity.get('class'), {}).get('category') == 'displayfilter']
    named = {}
    for entity in filters:
        named.setdefault(entity['name'], entity)
        named.setdefault(entity['identity'], entity)

    def film(entity, seen):
        if entity['identity'] in seen:
            return False
        seen = seen | {entity['identity']}
        return develops(entity) or any(film(named[name], seen) for name in read_by(entity) if name in named)
    return {entities.filter_key(entity) for entity in filters if film(entity, frozenset())}


def among(snapshot, keys):
    """Which of these buffers hold a film's picture, as the render makes it or over the denoised beauty."""
    held = films(snapshot)
    return {key for key in keys if entities.filter_buffer(key) in held}


def shown(display, snapshot, key):
    """How a buffer is shown, or saved as a picture to look at, where display is how the scene's are: a film's in plain
    sRGB, any other as it is. The exposure stays, and a LUT that comes after the view (a monitor's); one that comes
    before it is made for the render's linear numbers. Raw stays raw: it shows any buffer's numbers."""
    if entities.filter_buffer(key) is None or display.get('view') == 'raw' or not among(snapshot, [key]):
        return display
    return dict(display, view='srgb', lut='' if display.get('lut_space') == 'linear' else display.get('lut', ''))


def undone(display):
    """The image tool's arguments that take a film's picture back through the view of these display settings: to the
    numbers, in the scene's working space, that the view shows as the print. None under plain sRGB, which shows the film as
    it is, and raw. The exposure and a LUT are left: they are laid over the whole Composite."""
    view = values(display)
    if view['view'] in ('srgb', 'raw'):
        return []
    from .working_space import TO_AP1, TO_REC709, matrix_argument
    args = ['--ccmatrix', matrix_argument(TO_REC709)] if view['working_space'] == 'acescg' else []
    if view['view'] == 'reinhard':
        # The view is v / (1 + v).
        args += ['--clamp:min=0:max=0.99', '--dup', '--mulc', '-1', '--addc', '1', '--div']
    else:
        # A print's white is 1, which ACES 1.3 shows of 16 and ACES 2.0 of 128; of more, the way back made 47,000.
        args += ['--clamp:min=0:max=1', '--colorconvert', 'linear', 'sRGB']
        if view['config']:
            args += ['--colorconfig', view['config']]
        args += ['--ociodisplay:inverse=1:from=' + view['source'], view['display'], view['ocio_view']]
    if from_ap1(view):
        args += ['--ccmatrix', matrix_argument(TO_AP1)]
    return args


def back(keys, files, channels, display, folder):
    """The films (keys) among a composite's buffers, each taken back through the view into a file of its own (R, G, B) in
    folder: the steps that do it, [(arguments, the file they make, the arguments in their place should they fail, what is
    then said)], and {key: that file}; nothing where the view needs none. channels: what picks each out of its file."""
    undo = undone(display) if keys else []
    steps, made = [], {}
    for key in sorted(keys) if undo else ():
        made[key] = Path(folder) / ('film-%s.exr' % key)
        taken = ['--no-autopremult', str(files[key]), '--fixnan', 'black'] + (channels.get(key) or ['--ch', '0,1,2']) + ['--chnames', 'R,G,B']
        written = ['-d', 'float', '-o', str(made[key])]
        steps.append((taken + undo + written, made[key], taken + written, NOT_UNDONE))
    return steps, made

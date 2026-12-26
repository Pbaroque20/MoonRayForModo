# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A dwVintageFilter's film made by the preview itself.

MoonRay runs a scene's display filters over its picture as it renders, and the pictures of other renderers go through a
program of their own (live_filters), through files. A film is worked out of the beauty alone, in a few milliseconds, so
XPU2's and MoonLightIPR's sessions develop the pictures they make themselves, as fast as they make them
(native-port/modo_film_image.h). Here is which films are theirs to make, and the line that tells them of one: the film's
buffer, what its filter is set to, the scene's frame, by which grain moves, and the table a film is drawn through."""
from . import denoised_filters, entities

# What the film is worked out from, by the filter's own names (vintage/film_settings.h reads the same).
SETTINGS = ('stock', 'exposure', 'grain', 'film_width_mm', 'grain_size_um', 'grain_motion', 'grain_period', 'halation_um',
            'seed', 'halation', 'mix')


def made(filters):
    """{buffer: filter} of the dwVintageFilters, among a scene's display filters, whose film a preview can make: those that
    read the beauty itself. One that reads another filter, or another of the render's outputs, needs that filter run first."""
    names = {entity.get(held) for entity in filters for held in ('name', 'identity')}
    found = {}
    for entity in filters:
        if entity.get('class') != 'VintageFilter':
            continue
        try:
            entity = dict(entity, parameters=entities.validate('VintageFilter', entity.get('parameters') or {}))
        except ValueError:
            continue
        reads = denoised_filters.read_by(entity)
        if reads and all(denoised_filters.is_beauty(name) and name not in names for name in reads):
            found[entities.filter_key(entity)] = entity
    return found


def listed(items):
    """The buffers of the films a preview can make, among a scene's display filters as the preview's list was made from them
    (denoised_filters.buffers)."""
    try:
        return set(made(entities.completed_filters(denoised_filters.of_items(items), [])))
    except (KeyError, ValueError):
        return set()


def _of_category(snapshot, category):
    # (Not entities.checked, which looks over every item of the scene and its files: this is asked at each step of a drag.)
    catalog = entities.catalog()
    return [entity for entity in (snapshot or {}).get('entities') or () if catalog.get(entity.get('class'), {}).get('category') == category]


def of(snapshot, key):
    """The dwVintageFilter whose film a buffer is, over the beauty or the denoised one, where a preview can make it; None
    for any other buffer."""
    buffer = entities.filter_buffer(key)
    return None if buffer is None else made(_of_category(snapshot, 'displayfilter')).get(buffer)


def line(snapshot, key, table=None):
    """What a session is told, to develop its pictures with this buffer's film; '' where that is not one it can make. table:
    the display's table a film is drawn through (display_table, of film_view.shown), its file; None: the film's numbers alone
    are handed over, and shown through the display as other pictures are. own=1 has the picture's own numbers come beside the
    film's, so that choosing Beauty shows it at once."""
    entity = of(snapshot, key)
    if entity is None:
        return ''
    from .rdla import number
    entity = entities.told_the_camera(entity, {'entities': _of_category(snapshot, 'camera'), 'camera': snapshot.get('camera')})
    words = [key] + ['%s=%s' % (name, number(entities.value(entity, name))) for name in SETTINGS]
    frame = snapshot.get('frame')
    if frame is not None:
        words.append('frame=%d' % max(0, int(round(float(frame)))))  # as the scene for MoonRay has it (rdla)
    words.append('own=1')
    if table:
        words.append('table=%s' % table)    # to the line's end: a path may hold spaces
    return ' '.join(words)

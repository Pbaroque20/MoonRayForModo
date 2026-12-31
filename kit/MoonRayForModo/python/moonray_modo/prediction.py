# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""How long a render would take at another size, told from the ones there are (the user, 2026-12-31: "a predictive diagnostic how much
rendering time would take from a current render to larger or smaller render size").

A render's time grows with its pixels, and has a part that does not: the scene made ready before it, the same at any size, and what the
renderer does whatever the size of its picture. XPU2's graphics card, for one, is never quite full with a small picture: each scene tried
took as much longer as so many pixels more would have taken (SPARE), whatever a pixel of it costs.

Its textures are read on demand, piece by piece, at their finest level wherever they are seen at all: a render of four times the pixels read
2 to 6 in a hundred more of them (tests/test_prediction.py has the figures), so that they are of the part that stays.

Where the same scene was rendered at other sizes as well, what is asked for lies between those, or past the nearest.

Plain Python, nothing of Modo's or Qt's: prediction_view shows it."""
import math

# How far another size may be from this one, per cent of its width; and the sides a picture may have.
LEAST, MOST, SMALLEST, LARGEST = 5, 1000, 16, 16384
# In pixels: what a render takes that does not grow with its picture, by the pixels that take as long. Of XPU2, three scenes from 0.2 to 8.3
# million pixels, 52 forecasts of one from another: 8 in a hundred off on average, 25 at the worst (a scene the graphics card renders alone).
SPARE = {'xpu2': 100000.0}
# How far off a forecast may be, a share of it: for a size among those there are, or beside one; and that much more for each doubling of the
# pixels past them.
NEAR, FARTHER = 0.05, 0.05


class Foretold:
    """What a render would take at another size: the size, the rendering's seconds and how far off that may be (a share of it), the
    seconds the scene took to be made ready, and the renders it was told from."""

    def __init__(self, size, seconds, apart, ready, told_by):
        self.size, self.seconds, self.apart, self.ready, self.told_by = size, seconds, apart, ready, told_by

    def between(self):
        return self.seconds * (1 - self.apart), self.seconds * (1 + self.apart)


def sized(size, percent):
    """A picture's size at so many per cent of its width and height."""
    scale = min(MOST, max(LEAST, float(percent))) / 100.0
    return tuple(min(LARGEST, max(SMALLEST, int(round(side * scale)))) for side in size)


def refused(take):
    """Why nothing can be told from a render, '' where it can."""
    if take is None or not take.size:
        return 'How long another size would take is said here once a render is finished.'
    if take.seconds is None or take.by_hand:
        return 'This picture was kept before its render had ended: how long another size would take is told from a finished one.'
    return ''


def alike(take, others):
    """Those of other renders that are of the same scene, from the same camera, with the same settings and by the same renderer: the
    size alone is another."""
    from . import takes
    found = []
    for other in others:
        if (other is take or other.engine != take.engine or not other.size or tuple(other.size) == tuple(take.size) or other.seconds is None or other.by_hand
                or not take.settings or not other.settings or not take.parts or other.parts != take.parts):
            continue
        if not takes.changes(take.settings, other.settings, (take.engine,)):
            found.append(other)
    return found


def _pixels(size):
    return float(size[0]) * float(size[1])


def _time(known, spare, there):
    """The seconds a picture of so many pixels takes, by those known, {pixels: seconds}: between the two next to it, or as the nearest one's
    grow with its pixels."""
    under, over = [at for at in known if at <= there], [at for at in known if at >= there]
    if under and over:
        low, high = max(under), min(over)
        if low == high:
            return known[low]
        share = (there - low) / (high - low)
        return known[low] + share * (known[high] - known[low])
    nearest = max(under) if under else min(over)
    return known[nearest] * (there + spare) / (nearest + spare)


def at(take, percent, others=()):
    """What this render would take at so many per cent of its width and height (Foretold). others: the scene's other renders, of which those
    that differ in size alone are gone by."""
    told_by = alike(take, others)
    size, known = sized(take.size, percent), {}
    # (Of two renders of one size the later one's time.)
    for one in told_by + [take]:
        known[_pixels(one.size)] = one.seconds
    there = _pixels(size)
    past = max(0.0, math.log(there / max(known), 2), math.log(min(known) / there, 2))
    apart = 0.0 if there in known else min(0.5, NEAR + FARTHER * past)
    ready = max(0.0, take.whole - take.seconds) if take.whole is not None else None
    return Foretold(size, _time(known, SPARE.get(take.engine, 0.0), there), apart, ready, [take] + told_by)


def said(take, foretold):
    """What is said of it, in up to three sentences: how long it is about, between what, and what that is told from."""
    from . import takes
    if not foretold.apart:
        same = next((one for one in foretold.told_by if tuple(one.size) == tuple(foretold.size)), take)
        return takes.time_words(foretold.seconds), '', 'Render %d is of this size, and took that long.' % same.number
    low, high = foretold.between()
    apart = takes.time_words(low) != takes.time_words(high)
    names = ['%d' % one.number for one in foretold.told_by]
    source = ('Told from render %s, which took %s.' % (names[0], takes.time_words(take.seconds)) if len(names) == 1 else
              'Told from renders %s, which differ in size alone.' % takes.listed(names))
    if foretold.ready is not None and foretold.ready >= 1:
        source += ' The scene was made ready in %s before that: that part is the same at any size.' % takes.time_words(foretold.ready)
    return ('About %s' % takes.time_words(foretold.seconds), 'between %s and %s' % (takes.time_words(low), takes.time_words(high)) if apart else '', source)

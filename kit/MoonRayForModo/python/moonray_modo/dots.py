# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The numbers and colours of the Diagnostics' pictures by the geometry adapter (native-modo/dots.cpp).

A picture has a hundred thousand dots, and the panel shows up to a dozen of them: number by number in Python that held Modo up for a
second (the user, 2026-12-29: "would it be faster if diagnostic images were also in c++?"). Each of these answers None where there is no
adapter, or an older one, and who asks then does the same in Python (render_noise, light_shares); shades does so itself."""
import array
import ctypes

_AT, _INT, _REAL = ctypes.c_void_p, ctypes.c_int, ctypes.c_double


def rows_native():
    from . import rows
    return rows._native()


def _function(name, *takes):
    found = getattr(rows_native(), name, None)
    if found is not None and found.argtypes is None:
        found.argtypes, found.restype = takes, _INT
    return found


def _at(held):
    return held.buffer_info()[0]


def _room(kind, count):
    return array.array(kind, bytes(array.array(kind).itemsize * count))


def _noise():
    return _function('MR_noise_dots', _AT, _AT, _INT, _INT, _INT, _AT, _AT, _AT, _AT, _AT)


def here():
    """Whether the adapter works them out."""
    return _noise() is not None


def noise(errors, taken, across, up, fine):
    """A render's noise and samples, from the numbers of the two small pictures (render_noise.steps), three a dot, fine dots across a
    spot, across by up spots: (whether it has any noise to tell, the noise of each spot, its samples a pixel, the noise of each dot, its
    samples, (the noise over the spots, that of the worst, the samples a pixel; None for what is not known))."""
    work, dots = _noise(), across * up * fine * fine
    if work is None or dots < 1 or len(errors) != 3 * dots or len(taken) != 3 * dots:
        return None
    made, figures = [_room('f', count) for count in (across * up, across * up, dots, dots)], _room('d', 3)
    told = work(_at(errors), _at(taken), across, up, fine, *([_at(one) for one in made] + [_at(figures)]))
    if told < 0:
        return None
    return (bool(told), *made, tuple(value if value == value else None for value in figures))


def files(beauty, readings, width, height, fine):
    """The numbers of a render's two small pictures (render_noise.steps) out of the files MoonRay wrote of it, (errors, taken), or None: no
    adapter, or files of another kind than the kit asks MoonRay for."""
    work = _function('MR_render_dots', ctypes.c_wchar_p, ctypes.c_wchar_p, _INT, _INT, _INT, _AT, _AT)
    if work is None:
        return None
    count = ((width + 7) // 8) * ((height + 7) // 8) * fine * fine * 3
    errors, taken = _room('f', count), _room('f', count)
    return (errors, taken) if work(str(beauty), str(readings), width, height, fine, _at(errors), _at(taken)) else None


def shades(values, across, up, per, most, nothing, last):
    """Numbers (floats, or a byte each), the bottom row first, as a byte each, the top row first: the place of a number over per among so many
    shades from none to most, 0 to last (up to 254), which a table has the colours of (the user, 2026-12-29: "since the dots are within a
    range, couldn't they be batched and indexed?"). last + 1: what is not a number, and with nothing what is nothing."""
    work = _function('MR_dot_shades', _AT, _INT, _INT, _INT, _REAL, _REAL, _INT, _INT, _AT)
    whole, made = isinstance(values, bytes), _room('B', across * up)
    if work is not None and len(values) == across * up and (whole or getattr(values, 'typecode', '') == 'f') and not work(
            values if whole else _at(values), whole, across, up, per, most, bool(nothing), last, _at(made)):
        return made.tobytes()
    return bytes(last + 1 if value != value or nothing and not value > 0 else max(0, min(last, int(value / per * (last / most))))
                 for first in range(across * (up - 1), -1, -across) for value in values[first:first + across])


def light(numbers):
    """The light in each dot of a small picture, from its numbers, three a dot (light_shares._light)."""
    work = _function('MR_light_dots', _AT, ctypes.c_longlong, _AT)
    if work is None or not len(numbers):
        return None
    made = _room('d', len(numbers) // 3)
    work(_at(numbers), len(made), _at(made))
    return made


def share(part, whole, across, up, fine):
    """What part of the light at each dot some of it is (light_shares.Whole.part): (the light of the part, the share at the spot that has
    the most of it, a byte a dot)."""
    work = _function('MR_light_share', _AT, _AT, _INT, _INT, _INT, _AT, _AT)
    if work is None or not len(whole) == len(part) == across * up:
        return None
    part, whole = (held if isinstance(held, array.array) and held.typecode == 'd' else array.array('d', held) for held in (part, whole))
    picture, sums = _room('B', across * up), _room('d', 3)
    if work(_at(part), _at(whole), across, up, fine, _at(picture), _at(sums)):
        return None
    return sums[0], sums[2], picture.tobytes()

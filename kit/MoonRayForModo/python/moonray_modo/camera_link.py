# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The two-way link between a MoonRay camera's lens channels and its Modo camera's own, while it takes its lens from the
Modo camera (modo_lens on, the default).

A MoonRay perspective or tilt-shift camera is a Modo camera too. With modo_lens on, what renders is the Modo camera's
lens (camera_convert.lens): its Focal Length, Depth of Field, F-Stop, Focus Distance, Iris Blades and Rotation, and its
stereo eyes. Its own mr_ channels of the same settings showed in the Channels list but did nothing, and editing either
side left the other as it was (a tester, 2026-11-29: "changing the MR_focal doesn't change the focal length of the MODO
settings of the camera"). Now an edit to either side is written to the other (lxserv/moonray_entities.py: a channel
listener and moonray.entity.lensLink), so whichever an artist edits is what renders and what both sides show.

Not linked: the film width and the film offsets, which the render works out from Modo's film, Film Fit and the render's
resolution together (camera.framing), with no one Modo channel each to write back."""
import math

# (the MoonRay attribute, the Modo channel, the MoonRay value from the Modo one, the Modo value from the MoonRay one)
LINKS = (
    ('focal', 'focalLen', lambda m: m * 1000.0, lambda r: r / 1000.0),          # millimetres, metres
    ('dof', 'dof', bool, bool),
    ('dof_aperture', 'fStop', float, float),
    ('dof_focus_distance', 'focusDist', float, float),
    ('bokeh_sides', 'irisBlades', lambda m: max(0, int(m)), lambda r: max(0, int(r))),
    ('bokeh_angle', 'irisRot', math.degrees, math.radians),                      # degrees, radians
    ('stereo_interocular_distance', 'ioDist', float, float),
    ('stereo_convergence_distance', 'convDist', float, float),
)
PREFIX = 'mr_'
# The cameras whose lens is linked: those that take Modo's lens whole (camera_convert.lens).
LINKED_CAMERAS = ('PerspectiveCamera', 'TiltShiftCamera')
# A bokeh is on from three blades (camera_convert.lens): MoonRay's switch is linked to Modo's blades too.
BOKEH_BLADES = 5


def watched():
    """Every channel name whose edit is linked: the mr_ ones and the Modo ones, and MoonRay's bokeh switch."""
    names = {PREFIX + 'bokeh'}
    for attribute, modo_name, _, _ in LINKS:
        names.add(PREFIX + attribute), names.add(modo_name)
    return names


def partners(changed):
    """The channels whose pending edit an edit to channel changed replaces: the other side of its link (and the bokeh
    switch with Modo's blades). Both sides edited before the link ran, the later edit is the one followed; queued in
    the order first seen, the older won (a new MoonRay camera's Modo focal length, set as it was made, put back over
    the mr_focal set just after: the cameras soak, 2026-11-30)."""
    found = set()
    for attribute, modo_name, _, _ in LINKS:
        if changed == PREFIX + attribute:
            found.add(modo_name)
        elif changed == modo_name:
            found.add(PREFIX + attribute)
    if changed == PREFIX + 'bokeh':
        found.add('irisBlades')
    elif changed == 'irisBlades':
        found.add(PREFIX + 'bokeh')
    return found


def other_side(changed, read):
    """What to write so both sides agree after an edit to channel changed: [(channel, value)], from read(channel) of
    the camera's current values. Nothing where they agree already (an edit's own echo)."""
    writes = []
    if changed == PREFIX + 'bokeh':
        on, blades = bool(read(changed)), int(read('irisBlades') or 0)
        if on and blades < 3:
            sides = int(read(PREFIX + 'bokeh_sides') or 0)
            writes.append(('irisBlades', sides if sides >= 3 else BOKEH_BLADES))
        elif not on and blades >= 3:
            writes.append(('irisBlades', 0))
        return writes
    for attribute, modo_name, to_moonray, to_modo in LINKS:
        mr = PREFIX + attribute
        if changed == mr:
            target, value = modo_name, to_modo(read(mr))
        elif changed == modo_name:
            target, value = mr, to_moonray(read(modo_name))
        else:
            continue
        if not agree(read(target), value):
            writes.append((target, value))
        if attribute == 'bokeh_sides':
            # MoonRay's bokeh switch follows the blades, as the render takes it from them (three or more: on).
            on = int(value if target == 'irisBlades' else read('irisBlades') or 0) >= 3
            if bool(read(PREFIX + 'bokeh')) != on:
                writes.append((PREFIX + 'bokeh', on))
        break
    return writes


def writes(changed, read):
    """What to write so both sides agree after edits to the channels changed, in the order edited: [(channel, value)], each edit looked
    at with what the ones before it have written. Nothing where every pair agrees: there is then no step to add to Modo's undo."""
    made = {}
    for name in changed:
        made.update(other_side(name, lambda channel: made[channel] if channel in made else read(channel)))
    return list(made.items())


def agree(a, b):
    if isinstance(b, bool) or isinstance(a, bool):
        return bool(a) == bool(b)
    try:
        return abs(float(a) - float(b)) <= 1e-6 * max(1.0, abs(float(b)))
    except (TypeError, ValueError):
        return a == b

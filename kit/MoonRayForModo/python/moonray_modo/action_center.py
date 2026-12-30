# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Where Modo's action center and action axis put its transform tools for the items selected: the place the handles in the preview's
picture stand at, the ways they point, and what a pull at them does with several items (transform_widget; the user, 2026-12-30: "it
should support the orientation/action center hotkeys").

As Modo's own tools were measured to do it with items in its window (tools/probe_gui_action_centers.py): with none set, Parent, and
Pivot with the Parent's axis, each item is moved along its parent's axes and turned by its own rotation channels; with Local each
goes by its own axes; the others take all of them as one, about one place. A work plane that has been turned is what every one of
them moves along but Local. (There, and with several items, Modo scales about a place told in the work plane's own numbers; here it
is about the one the handles stand at.)"""
from .transform_widget import AXES, add, cross, dot, matrix_of, unit

# How several items are taken: each by its own channels, each by its own axes, or all as one about the widget's centre.
EACH, OWN, GROUP = 'each', 'own', 'group'

# Modo's action centers (resrc/presets.cfg), each the center and the axis it is made of.
PRESETS = {
    'actr.auto': ('auto', 'auto'), 'actr.select': ('select', 'select'), 'actr.selectauto': ('select', 'auto'),
    'actr.element': ('element', 'element'), 'actr.border': ('border', 'select'), 'actr.screen': ('view', 'view'),
    'actr.origin': ('origin', 'origin'), 'actr.parent': ('parent', 'parent'), 'actr.local': ('local', 'local'),
    'actr.pivot': ('pivot', 'pivot'), 'actr.pivotparent': ('pivot', 'parent'), 'actr.worldAxis': ('pivot', 'origin'),
    'actr.parentAxis': ('pivot', 'parent'), 'actr.localAxis': ('pivot', 'local'),
}
CENTERS = ('auto', 'select', 'border', 'element', 'view', 'origin', 'parent', 'local', 'pivot')
AXIS = ('auto', 'select', 'element', 'view', 'origin', 'parent', 'local', 'pivot')


def active(on):
    """The center and the axis Modo's tools go by, or None for one that is not set. on: whether a tool of Modo's is on."""
    for name, pair in PRESETS.items():
        if on(name):
            return pair
    return next((name for name in CENTERS if on('center.' + name)), None), next((name for name in AXIS if on('axis.' + name)), None)


class Stand:
    """Where the widget stands and how it takes the items: centre, axes, the ways its rings go round (rings: an item's rotation
    channels need not turn about ways at right angles), and how (EACH, OWN, GROUP)."""

    def __init__(self, centre, axes, how, rings=None, ground=False):
        self.centre, self.axes, self.how, self.ground = list(centre), [list(a) for a in axes], how, ground
        self.rings = [list(a) for a in rings] if rings else self.axes

    def key(self):
        """What tells two apart, for whether the widget is to be drawn anew."""
        return self.how, tuple(round(v, 9) for v in self.centre), tuple(tuple(round(v, 6) for v in a) for a in [*self.axes, *self.rings])


def mean(points):
    return [sum(p[i] for p in points) / len(points) for i in range(3)]


def averaged(held):
    """The items' axes, averaged: one item's own."""
    if len(held) == 1:
        return held[0].axes
    z = unit(mean([one.axes[2] for one in held]))
    y = mean([one.axes[1] for one in held])
    y = unit(add(y, z, -dot(y, z)))
    if not any(z) or not any(y):
        return held[-1].axes
    return [cross(y, z), y, z]


def plane_axes(turn):
    """A work plane's axes, from its rotation (radians, about X, Y and Z)."""
    return matrix_of(turn, 'yxz')


def stand(pair, held, view, plane=None):
    """A Stand for the items (transform_widget.Held, the last selected last). view: the picture's own right, up and back; plane:
    the axes of Modo's work plane where that has been turned."""
    center, axis = pair
    last = held[-1]
    if axis == 'local' or (center == 'local' and axis is None):
        return Stand(last.place, last.axes, OWN)
    if axis in (None, 'parent') and center in (None, 'parent', 'pivot', 'local'):
        return Stand(last.place, plane or last.above, EACH, last.gimbal, ground=bool(plane))
    axes = {'view': view, 'element': last.axes, 'parent': last.above, 'pivot': last.above, 'select': averaged(held)}.get(axis, AXES)
    if plane and axis != 'view':
        axes = plane
    if center == 'origin':
        centre = [0.0, 0.0, 0.0]
    elif center in ('pivot', 'local'):
        centre = last.place
    elif center == 'element':
        centre = last.zero
    elif center == 'parent':
        centre = last.root
    else:
        centre = mean([one.zero for one in held])
    return Stand(centre, axes, GROUP)

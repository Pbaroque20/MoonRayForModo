# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The two-way link of a MoonRay camera's lens channels and its Modo camera's own (camera_link)."""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'kit', 'MoonRayForModo', 'python'))
from moonray_modo import camera_link  # noqa: E402


def reader(values):
    return lambda channel: values.get(channel, 0)


class CameraLinkTests(unittest.TestCase):
    def test_focal_follows_both_ways(self):
        self.assertEqual(camera_link.other_side('mr_focal', reader({'mr_focal': 50.0, 'focalLen': 0.035})),
                         [('focalLen', 0.05)])
        writes = camera_link.other_side('focalLen', reader({'mr_focal': 50.0, 'focalLen': 0.085}))
        self.assertEqual(writes[0][0], 'mr_focal')
        self.assertAlmostEqual(writes[0][1], 85.0)

    def test_fstop_and_focus(self):
        self.assertEqual(camera_link.other_side('mr_dof_aperture', reader({'mr_dof_aperture': 2.8, 'fStop': 8.0})),
                         [('fStop', 2.8)])
        self.assertEqual(camera_link.other_side('focusDist', reader({'mr_dof_focus_distance': 1.0, 'focusDist': 3.5})),
                         [('mr_dof_focus_distance', 3.5)])

    def test_angle_degrees_and_radians(self):
        writes = camera_link.other_side('mr_bokeh_angle', reader({'mr_bokeh_angle': 90.0, 'irisRot': 0.0}))
        self.assertEqual(writes[0][0], 'irisRot')
        self.assertAlmostEqual(writes[0][1], math.pi / 2)

    def test_echo_writes_nothing(self):
        # The other side's own edit arriving back: both agree already.
        self.assertEqual(camera_link.other_side('focalLen', reader({'mr_focal': 50.0, 'focalLen': 0.05})), [])
        self.assertEqual(camera_link.other_side('dof', reader({'mr_dof': True, 'dof': 1})), [])

    def test_bokeh_switch_sets_blades(self):
        self.assertEqual(camera_link.other_side('mr_bokeh', reader({'mr_bokeh': True, 'irisBlades': 0})),
                         [('irisBlades', camera_link.BOKEH_BLADES)])
        self.assertEqual(camera_link.other_side('mr_bokeh', reader({'mr_bokeh': True, 'irisBlades': 0, 'mr_bokeh_sides': 7})),
                         [('irisBlades', 7)])
        self.assertEqual(camera_link.other_side('mr_bokeh', reader({'mr_bokeh': False, 'irisBlades': 6})),
                         [('irisBlades', 0)])
        self.assertEqual(camera_link.other_side('mr_bokeh', reader({'mr_bokeh': True, 'irisBlades': 6})), [])

    def test_blades_set_bokeh_switch(self):
        writes = camera_link.other_side('irisBlades', reader({'irisBlades': 6, 'mr_bokeh_sides': 0, 'mr_bokeh': False}))
        self.assertEqual(writes, [('mr_bokeh_sides', 6), ('mr_bokeh', True)])
        writes = camera_link.other_side('mr_bokeh_sides', reader({'mr_bokeh_sides': 0, 'irisBlades': 6, 'mr_bokeh': True}))
        self.assertEqual(writes, [('irisBlades', 0), ('mr_bokeh', False)])

    def test_writes_nothing_where_the_sides_agree(self):
        """The kit runs its command, a step of Modo's undo, only where there is something to write (moonray_entities.link_lenses).
        Run after every edit it left an empty step, and Undo had to be pressed twice."""
        both = {'mr_focal': 85.0, 'focalLen': 0.085, 'mr_dof_aperture': 4.0, 'fStop': 4.0, 'mr_bokeh': True, 'mr_bokeh_sides': 6, 'irisBlades': 6}
        self.assertEqual(camera_link.writes(['focalLen', 'fStop', 'irisBlades', 'mr_bokeh'], reader(both)), [])
        self.assertEqual(camera_link.writes([], reader({})), [])
        self.assertEqual(camera_link.writes(['focalLen', 'fStop'], reader(dict(both, fStop=2.8))), [('mr_dof_aperture', 2.8)])

    def test_writes_see_the_ones_before_them(self):
        """The blades set on MoonRay's side and its switch turned on, in one go: the switch is looked at with Modo's blades already
        written, as when each was written before the next was looked at."""
        values = {'mr_bokeh_sides': 7, 'irisBlades': 0, 'mr_bokeh': True}
        self.assertEqual(camera_link.writes(['mr_bokeh_sides', 'mr_bokeh'], reader(values)), [('irisBlades', 7)])
        # Turned off after it: the blades go again, and what is written last is what stays.
        values = {'mr_bokeh_sides': 7, 'irisBlades': 0, 'mr_bokeh': False}
        self.assertEqual(camera_link.writes(['mr_bokeh_sides'], reader(values)), [('irisBlades', 7), ('mr_bokeh', True)])

    def test_watched_names(self):
        names = camera_link.watched()
        for name in ('mr_focal', 'focalLen', 'fStop', 'mr_bokeh', 'irisBlades', 'ioDist', 'mr_stereo_convergence_distance'):
            self.assertIn(name, names)
        self.assertNotIn('apertureX', names)

    def test_a_later_edit_replaces_its_partners_pending_one(self):
        """Both sides of a link edited before it runs: the later edit is followed (the watcher drops its partner's pending
        edit). Before, the older won: a new camera's focal length set as it was made overwrote the mr_focal set after."""
        self.assertEqual(camera_link.partners('mr_focal'), {'focalLen'})
        self.assertEqual(camera_link.partners('focalLen'), {'mr_focal'})
        self.assertIn('irisBlades', camera_link.partners('mr_bokeh'))
        self.assertIn('mr_bokeh', camera_link.partners('irisBlades'))
        self.assertEqual(camera_link.partners('apertureX'), set())
        # The watcher's queue as it now keeps it: focalLen (made), then mr_focal (the artist's): mr_focal alone, last.
        held = []
        for name in ('focalLen', 'mr_focal'):
            drop = camera_link.partners(name) | {name}
            held[:] = [n for n in held if n not in drop] + [name]
        self.assertEqual(held, ['mr_focal'])
        values = {'mr_focal': 50.0, 'focalLen': 0.75}
        writes = [w for n in held for w in camera_link.other_side(n, values.get)]
        self.assertEqual(writes, [('focalLen', 0.05)])


if __name__ == '__main__':
    unittest.main()

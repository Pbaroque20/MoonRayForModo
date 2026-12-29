# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The numbers of the Diagnostics' pictures by the geometry adapter (dots; native-modo/dots.cpp) against the Python that stands in for it,
and how fine a render's pictures are. No Modo or Qt; the pictures themselves: tools/check_takes.py."""
import array
import math
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import dots, light_shares, render_noise  # noqa: E402

NOTHING = float('nan')


def without():
    """As if there were no adapter."""
    return mock.patch.object(dots, '_function', lambda *asked: None)


def pictures(across, up, outside=0.1, halves=True, seed=7):
    """The image tool's two small pictures of a made-up render: some dots have no pixel that could be compared, or only some."""
    chance, errors, taken = random.Random(seed), array.array('f'), array.array('f')
    for _ in range(across * up):
        part = 0.0 if chance.random() < outside else chance.choice((0.25, 0.5, 1.0))
        errors.extend((part * chance.uniform(1, 60), part, part * 0.3 if halves else 0.0))
        taken.extend((part * chance.randint(1, 64), part, part))
    return errors, taken


def close(test, found, wanted, places=5):
    test.assertEqual(len(found), len(wanted))
    for place, (a, b) in enumerate(zip(found, wanted)):
        test.assertEqual(a == a, b == b, place)
        if a == a:
            test.assertAlmostEqual(a / b if b else a, 1.0 if b else 0.0, places, place)


@unittest.skipUnless(dots.here(), 'needs the geometry adapter with dots.cpp')
class ByTheAdapter(unittest.TestCase):
    def test_the_figures_and_the_spots_of_a_render(self):
        for across, up, more in ((5, 4, {}), (1, 1, {'outside': 0.0}), (7, 3, {'outside': 0.6}), (6, 6, {'halves': False})):
            errors, taken = pictures(across, up, **more)
            found = render_noise.worked_out(across, up, errors, taken)
            with without():
                wanted = render_noise.worked_out(across, up, errors, taken)
            for name in ('noise', 'worst', 'samples'):
                (self.assertIsNone if wanted[name] is None else lambda value: self.assertAlmostEqual(value / wanted[name], 1.0, 6))(found[name])
            spots, same = found['spots'], wanted['spots']
            self.assertEqual(spots is None, same is None)
            if spots is not None:
                self.assertEqual((spots.across, spots.up, spots.size, spots.fine), (across, up, render_noise.SPOT, None))
                close(self, spots.noise, same.noise)
                close(self, spots.samples, same.samples)

    def test_finer_dots_change_no_spot(self):
        across, up = 6, 5
        errors, taken = pictures(2 * across, 2 * up)
        found = render_noise.worked_out(2 * across, 2 * up, errors, taken, 2)
        # What the tool gives a dot for a spot: the mean of its four.
        whole = [array.array('f'), array.array('f')]
        for y in range(up):
            for x in range(across):
                four = [(2 * y + j) * 2 * across + 2 * x + i for j in (0, 1) for i in (0, 1)]
                for held, made in zip((errors, taken), whole):
                    made.extend(sum(held[3 * place + part] for place in four) / 4 for part in range(3))
        with without():
            wanted = render_noise.worked_out(across, up, *whole)
        for name in ('noise', 'worst', 'samples'):
            self.assertAlmostEqual(found[name] / wanted[name], 1.0, 5)
        close(self, found['spots'].noise, wanted['spots'].noise, 4)
        close(self, found['spots'].samples, wanted['spots'].samples, 4)
        fine = found['spots'].fine
        self.assertEqual((fine.across, fine.up, fine.size, fine.fine), (2 * across, 2 * up, 4, None))
        close(self, fine.samples, [had / pixels if pixels else 0.0 for had, pixels in zip(taken[0::3], taken[1::3])])
        # Each dot's noise with that of those round it, as many pixels as a spot has or more; none where it has nothing of its own.
        around = lambda numbers: light_shares._soft(list(numbers), 2 * across)
        close(self, fine.noise, [error / compared if own else NOTHING for error, compared, own in zip(around(errors[0::3]), around(errors[1::3]), errors[1::3])])

    def test_what_is_the_same_everywhere_stays_so(self):
        errors, taken = array.array('f', [12.0, 1.0, 0.4] * 64), array.array('f', [16.0, 1.0, 1.0] * 64)
        found = render_noise.worked_out(8, 8, errors, taken, 2)
        self.assertEqual((set(found['spots'].fine.noise), set(found['spots'].fine.samples), found['noise'], found['worst'], found['samples']), ({12.0}, {16.0}, 12.0, 12.0, 16.0))

    def test_shades(self):
        chance = random.Random(2)
        floats = array.array('f', [NOTHING, 0.0, -3.0, 1e30, 4.0, 3.999] + [chance.uniform(-1, 5) for _ in range(78)])
        for values, per in ((floats, 1.0), (floats, 0.37), (bytes(range(84)), 20.0), (bytes(84), 255.0)):
            for nothing in (False, True):
                for last in (1, 64, 252, 254):
                    found = dots.shades(values, 12, 7, per, 4.0, nothing, last)
                    with without():
                        self.assertEqual(dots.shades(values, 12, 7, per, 4.0, nothing, last), found)

    def test_the_part_of_the_light(self):
        chance, across, up = random.Random(5), 5 * light_shares.FINE, 13 * light_shares.FINE
        for scale, dark in ((1.0, 0.0), (0.02, 0.5), (3.0, 0.9)):
            whole = [0.0 if chance.random() < dark else chance.uniform(0, 2) for _ in range(across * up)]
            part = [light * chance.uniform(-0.1, 1.2) * scale for light in whole]
            found = light_shares.Whole(whole, across).part(part)
            with without():
                wanted = light_shares.Whole(whole, across).part(part)
            self.assertAlmostEqual(found[0], wanted[0])
            self.assertAlmostEqual(found[1], wanted[1])
            self.assertLessEqual(max(abs(a - b) for a, b in zip(found[2], wanted[2])), 1)
        black = light_shares.Whole([0.0] * (across * up), across).part([0.0] * (across * up))
        self.assertEqual(black, (0.0, 0.0, bytes(across * up)))

    def test_the_light_of_three_channels(self):
        numbers = array.array('f', (random.Random(3).random() for _ in range(300)))
        found = light_shares._light(numbers)
        with without():
            self.assertEqual(light_shares._light(numbers), list(found))

    def test_sizes_that_do_not_fit_are_refused(self):
        errors, taken = pictures(4, 4)
        self.assertIsNone(dots.noise(errors, taken, 4, 4, 2))
        self.assertIsNone(dots.noise(errors, taken[:-3], 4, 4, 1))
        self.assertIsNone(dots.share([1.0] * 12, [1.0] * 12, 6, 2, 4))
        self.assertIsNone(dots.share([1.0] * 11, [1.0] * 12, 6, 2, 2))


class Shades(unittest.TestCase):
    def test_a_byte_a_dot_from_the_top(self):
        # Two rows of three, the lower one first; 4 is the most, of 252 shades: 1 is the place 63, where a ramp may have a step.
        rows = array.array('f', [0.0, 0.999, 1.0]), array.array('f', [NOTHING, 4.0, 9.0])
        self.assertEqual(list(dots.shades(rows[0] + rows[1], 3, 2, 1.0, 4.0, False, 252)), [253, 252, 252, 0, 62, 63])
        self.assertEqual(list(dots.shades(rows[0] + rows[1], 3, 2, 1.0, 4.0, True, 252)), [253, 252, 252, 253, 62, 63])
        with without():
            self.assertEqual(list(dots.shades(rows[0] + rows[1], 3, 2, 1.0, 4.0, True, 252)), [253, 252, 252, 253, 62, 63])


class Fineness(unittest.TestCase):
    def test_as_fine_as_a_window_shows(self):
        with mock.patch.object(dots, 'here', lambda: True):
            self.assertEqual([render_noise.fineness(*size) for size in ((400, 500), (1920, 1080), (2560, 1440), (3840, 2160), (8192, 4096))], [2, 2, 2, 1, 1])
        with mock.patch.object(dots, 'here', lambda: False):
            self.assertEqual(render_noise.fineness(1920, 1080), 1)

    def test_the_tool_makes_them(self):
        for fine, size in ((1, '53x34'), (2, '106x68')):
            arguments, _ = render_noise.steps('beauty.exr', 'readings.exr', 420, 270, 'made', fine)
            self.assertEqual(arguments.count(size), 2)
            self.assertEqual(arguments.count('424x272+0-2'), 2)

    def test_python_alone_makes_a_dot_a_spot(self):
        errors, taken = pictures(4, 3)
        with without():
            found = render_noise.worked_out(4, 3, errors, taken)
        self.assertEqual((found['spots'].across, found['spots'].up, found['spots'].size, found['spots'].fine), (4, 3, 8, None))
        self.assertTrue(math.isfinite(found['noise']))


if __name__ == '__main__':
    unittest.main()

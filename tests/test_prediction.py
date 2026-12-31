# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""How long a render would take at another size (prediction): held against renders that were made at several sizes, and what is told from
which of a scene's renders."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import prediction, takes  # noqa: E402

# XPU2 on an RTX 3090 and a processor of twelve threads, everything as the kit asks for it: {scene: [(width, height, seconds, the finest
# pieces of its textures it read)]}. A Lamborghini of 20 million triangles, the AC Cobra, and the coffee maker, which the card renders alone.
MADE = {'lamborghini': [(960, 540, 15.35, 86958), (1344, 756, 26.82, 89110), (1920, 1080, 46.61, 91742), (2688, 1512, 91.04, 93859), (3840, 2160, 188.0, 94973)],
        'cobra': [(960, 540, 3.55, 7289), (1344, 756, 5.99, 7410), (1920, 1080, 11.45, 7502), (2688, 1512, 21.08, 7612), (3840, 2160, 45.19, 7670)],
        'coffee maker': [(400, 500, 7.55, 0), (800, 1000, 22.83, 0), (1600, 2000, 101.02, 0), (2400, 3000, 229.87, 0)]}


def take(number, width, height, seconds, engine='xpu2', **more):
    held = dict(number=number, engine=engine, size=(width, height), seconds=seconds, whole=None, by_hand=False, settings={'samples': 4}, parts={'camera': 'a'})
    held.update(more)
    return SimpleNamespace(**held)


class Foretold(unittest.TestCase):
    def setUp(self):
        held = mock.patch.object(takes, 'changes', lambda before, after, engines=(): [] if before == after else ['a setting'])
        held.start()
        self.addCleanup(held.stop)

    def test_against_renders_that_were_made(self):
        far, inside, all_told = [], 0, 0
        for renders in MADE.values():
            for w, h, seconds, _ in renders:
                one = take(1, w, h, seconds)
                for width, height, took, _ in renders:
                    if width == w:
                        continue
                    found = prediction.at(one, 100.0 * width / w)
                    self.assertEqual(found.size, (width, height))
                    low, high = found.between()
                    far.append(abs(found.seconds / took - 1))
                    all_told += 1
                    inside += low <= took <= high
        self.assertLess(sum(far) / len(far), 0.09)
        self.assertLess(max(far), 0.26)
        self.assertGreater(inside / all_told, 0.85)

    def test_textures_are_of_the_part_that_stays(self):
        for renders in (MADE['lamborghini'], MADE['cobra']):
            pieces = {width: read for width, _, _, read in renders}
            self.assertLess(pieces[3840] / pieces[960], 1.1)       # sixteen times the pixels

    def test_between_two_renders_and_past_them(self):
        sizes = MADE['lamborghini']
        small, large = take(1, *sizes[0][:3]), take(2, *sizes[4][:3])
        found = prediction.at(small, 200, [small, large])
        self.assertEqual([one.number for one in found.told_by], [1, 2])
        self.assertLess(abs(found.seconds / sizes[2][2] - 1), 0.12)
        self.assertEqual(found.apart, prediction.NEAR)
        # A size that is there: as long as that one took, whichever is asked from.
        self.assertEqual((prediction.at(small, 400, [large]).seconds, prediction.at(small, 400, [large]).apart), (188.0, 0.0))
        self.assertEqual((prediction.at(large, 25, [small]).seconds, prediction.at(large, 100, [small]).seconds), (15.35, 188.0))
        # Past the largest, by the largest: the further, the less is known.
        beyond = prediction.at(small, 800, [large])
        self.assertAlmostEqual(beyond.seconds, 188.0 * (7680 * 4320 + prediction.SPARE['xpu2']) / (3840 * 2160 + prediction.SPARE['xpu2']), 3)
        self.assertAlmostEqual(beyond.apart, prediction.NEAR + 2 * prediction.FARTHER)

    def test_told_from_renders_that_differ_in_size_alone(self):
        one = take(1, 960, 540, 10.0)
        for name, other in (('another engine', take(2, 1920, 1080, 90.0, engine='moonray')), ('other settings', take(2, 1920, 1080, 90.0, settings={'samples': 8})),
                            ('another camera', take(2, 1920, 1080, 90.0, parts={'camera': 'b'})), ('stopped', take(2, 1920, 1080, 90.0, by_hand=True)),
                            ('not timed', take(2, 1920, 1080, None)), ('the same size', take(2, 960, 540, 90.0)), ('not looked over yet', take(2, 1920, 1080, 90.0, parts={}))):
            self.assertEqual([held.number for held in prediction.at(one, 200, [one, other]).told_by], [1], name)

    def test_another_engine_grows_with_its_pixels(self):
        self.assertAlmostEqual(prediction.at(take(1, 960, 540, 10.0, engine='moonray'), 200).seconds, 40.0)
        # (The coffee maker by MoonRay XPU, sixteen samples a pixel: 23.5 seconds at 400 x 500, 92.2 at twice that.)
        self.assertLess(abs(prediction.at(take(1, 400, 500, 23.55, engine='moonray'), 200).seconds / 92.21 - 1), 0.03)

    def test_sizes_a_picture_may_have(self):
        self.assertEqual(prediction.sized((1920, 1080), 50), (960, 540))
        self.assertEqual(prediction.sized((1920, 1080), 1), (96, 54))            # (no less than five per cent)
        self.assertEqual(prediction.sized((3840, 2160), 1000), (16384, 16384))
        self.assertEqual(prediction.sized((100, 100), 5), (16, 16))

    def test_what_is_said(self):
        one = take(3, 1920, 1080, 46.61, whole=52.0)
        self.assertEqual(prediction.said(one, prediction.at(one, 200)), (
            'About 3 m 00 s', 'between 2 m 33 s and 3 m 27 s',
            'Told from render 3, which took 47 s. The scene was made ready in 5.4 s before that: that part is the same at any size.'))
        self.assertEqual(prediction.said(one, prediction.at(one, 100)), ('47 s', '', 'Render 3 is of this size, and took that long.'))
        other = take(5, 960, 540, 15.35)
        self.assertEqual(prediction.said(one, prediction.at(one, 50, [other])), ('15 s', '', 'Render 5 is of this size, and took that long.'))
        self.assertTrue(prediction.said(one, prediction.at(one, 70, [other]))[2].startswith('Told from renders 3 and 5, which differ in size alone.'))
        self.assertEqual(prediction.refused(one), '')
        for refused in (None, take(1, 960, 540, None), take(1, 960, 540, 3.0, by_hand=True), SimpleNamespace(size=None)):
            self.assertTrue(prediction.refused(refused))


if __name__ == '__main__':
    unittest.main()

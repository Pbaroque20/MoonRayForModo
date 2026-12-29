# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What the preview window's Diagnostics recommend for a render (advice): what a render that stops at a noise comes to, foretold
from the noise and the samples of each spot of another; which settings that asks of XPU2 and of MoonRay, without a denoiser and
with one; what else stands in the way; and the sentences it is said in. The panel itself, with a button pressed and what came of
it: tools/check_takes.py, with Modo's own Qt."""
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import advice, render_noise, scene_settings, takes  # noqa: E402

NAN = float('nan')
FRAME = {'folder': 'nowhere', 'files': {}, 'snapshot': {}}


def spots(*parts):
    """A picture of these parts, (how many spots, their noise, their samples a pixel) each, in one row."""
    noise, samples = [], []
    for many, error, taken in parts:
        noise += [error] * many
        samples += [taken] * many
    return render_noise.Spots(len(noise), 1, noise, samples)


def take(engine, parts, seconds=10.0, stored=None, number=1, lights=0):
    """A finished render with these settings (as a scene stores them), whose spots came out so."""
    settings = scene_settings.complete(stored or {})
    made = takes.Take(number, 'scene', dict(FRAME), engine, settings, seconds=seconds, size=(640, 360),
                      sampling=takes.sampling(engine, settings, {'render_settings': settings['render'], '_pixel_samples': settings['samples'] ** 2}))
    made.spots, made.lights = spots(*parts), lights
    count = len(made.spots.noise)
    known = [error for error in made.spots.noise if error == error]
    made.samples = sum(made.spots.samples) / count
    made.noise, made.worst = math.sqrt(sum(error * error for error in known) / len(known)) if known else None, max(known, default=None)
    return made


def changed(found, place=0):
    """The settings an advice changes, {key: value as its control has it}."""
    return dict(found[place].changes)


def stored(**settings):
    return dict(settings)


def xpu2(samples=16, noise=10.0, spend='time', **more):
    return stored(xpu2_generations=dict({'on': True, 'samples': samples, 'noise': noise, 'spend': spend}, **more))


def adaptive(target=10.0, least=16, most=4096, **more):
    return stored(render=dict({'sampling_mode': 2, 'target_adaptive_error': target, 'min_adaptive_samples': least, 'max_adaptive_samples': most}, **more))


def index(key, value):
    """A choice's place in its list, as its control gives it."""
    entry = advice._entry(key)
    return [held for _, held in entry['choices']].index(value)


class Foretold(unittest.TestCase):
    def test_a_spot_needs_the_square_of_how_far_it_is(self):
        self.assertEqual(advice.forecast(spots((4, 20.0, 16.0)), 10.0, 1, 4096), (64.0, 10.0))
        # One that is there already stops at the fewest, a little noisier for it.
        samples, noise = advice.forecast(spots((4, 5.0, 64.0)), 10.0, 16, 4096)
        self.assertEqual((samples, noise), (16.0, 10.0))
        samples, noise = advice.forecast(spots((4, 5.0, 64.0)), 10.0, 32, 4096)
        self.assertEqual((samples, round(noise, 3)), (32.0, 7.071))

    def test_the_most_leaves_noise(self):
        samples, noise = advice.forecast(spots((1, 80.0, 16.0), (3, 10.0, 16.0)), 10.0, 16, 256)
        self.assertEqual((samples, noise), ((256 + 48) / 4, math.sqrt((20.0 ** 2 + 3 * 10.0 ** 2) / 4)))

    def test_a_spot_that_cannot_be_told_takes_the_fewest(self):
        self.assertEqual(advice.forecast(spots((1, NAN, 1.0), (1, 20.0, 16.0)), 10.0, 16, 4096)[0], 40.0)
        self.assertEqual(advice.forecast(spots((3, NAN, 0.0)), 10.0, 16, 4096), (0.0, 0.0), 'a region\'s surroundings have none')

    def test_how_much_is_too_noisy_by_more_than_chance(self):
        self.assertEqual(advice.noisier(spots((1, 12.0, 1), (1, 13.0, 1), (2, 5.0, 1), (4, NAN, 0)), 10.0), 0.25)

    def test_numbers_as_people_set_them(self):
        self.assertEqual([advice.friendly(number) for number in (0.3, 1, 1.2, 2.5, 3.5, 5, 7, 9, 13, 17, 25, 33, 49, 100, 4000)],
                         [1, 1, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 128, 4096])


class Xpu2(unittest.TestCase):
    def test_too_noisy_for_a_clean_picture_gets_the_samples_it_lacks(self):
        # As the coffee maker comes out of the settings a scene starts with.
        made = take('xpu2', [(80, 24.0, 11.5), (20, 40.0, 11.5)], 2.9, xpu2())
        found, note = advice.recommend(made, False)
        self.assertEqual(note, '')
        wanted = changed(found)
        # XPU2 goes on to half of Halt at Noise: 20 for a picture of 10.
        self.assertEqual(wanted['xpu2_noise'], advice.CLEAN * advice.HALT)
        self.assertGreaterEqual(wanted['xpu2_samples'], 96)
        self.assertEqual(sorted(wanted), ['xpu2_noise', 'xpu2_samples'])
        self.assertIn('The whole picture is noisier than 10', found[0].reason)
        self.assertGreater(found[0].seconds, 2.9 * 6)
        self.assertLess(found[0].noise, made.noise)

    def test_with_a_denoiser_it_stops_far_sooner(self):
        made = take('xpu2', [(95, 8.0, 40.0), (5, 12.0, 40.0)], 9.0, dict(xpu2(32), denoising={'engine': 'optix'}))
        found, note = advice.recommend(made, True)
        self.assertEqual(changed(found), {'xpu2_noise': advice.DENOISED * advice.HALT})
        self.assertLess(found[0].seconds, 0.8 * 9.0)
        self.assertIn('A denoiser makes as good a picture of a noise of', found[0].reason)
        # And none is turned on that is on.
        off = take('xpu2', [(95, 8.0, 40.0), (5, 12.0, 40.0)], 9.0, xpu2(32))
        found, _ = advice.recommend(off, True, 'oidn_cpu')
        self.assertEqual(found[0].changes[0], ('denoiser', [value for _, value in scene_settings.DENOISERS].index('oidn_cpu')))

    def test_a_denoiser_is_turned_off_where_none_is_wanted(self):
        made = take('xpu2', [(100, 9.0, 100.0)], 20.0, dict(xpu2(128, 20.0), denoising={'engine': 'optix'}))
        found, _ = advice.recommend(made, False)
        self.assertEqual(changed(found), {'denoiser': 0})
        self.assertEqual(found[0].reason, 'The picture is clean enough without one.')

    def test_a_scene_told_to_come_out_cleaner_is_left_at_that(self):
        # Halt at Noise 6 is no default: someone wants a noise of 3.
        made = take('xpu2', [(100, 6.0, 64.0)], 20.0, xpu2(64, 6.0))
        found, _ = advice.recommend(made, False)
        self.assertNotIn('xpu2_noise', changed(found))
        self.assertAlmostEqual(advice.aim(made, False), 3.0)
        self.assertIn('It ran out of samples before it got there.', found[0].reason)

    def test_uniform_sampling_and_a_bake(self):
        made = take('xpu2', [(50, 6.0, 64.0), (50, 20.0, 64.0)], 10.0, stored(samples=8, xpu2_generations={'on': False}))
        found, _ = advice.recommend(made, False)
        self.assertIn('xpu2_noise', changed(found))
        self.assertEqual(advice.apply(made.settings, found[0])['xpu2_generations']['noise'], 20.0)

    def test_right_as_it_is(self):
        made = take('xpu2', [(100, 9.5, 90.0)], 60.0, xpu2(128, 20.0))
        self.assertEqual(advice.recommend(made, False), ([], 'As clean as it needs to be, and in no more time than it takes.'))


class Moonray(unittest.TestCase):
    def test_uniform_sampling_becomes_adaptive(self):
        # Half the picture is clean long before the other half.
        made = take('moonray', [(50, 4.0, 64.0), (50, 20.0, 64.0)], 10.0, stored(samples=8))
        found, _ = advice.recommend(made, False)
        self.assertEqual(changed(found), {'sampling_mode': index('sampling_mode', 2)})
        self.assertIn('About half of the picture is noisier than 10', found[0].reason)
        # 16 for the one half, 256 for the other.
        self.assertAlmostEqual(found[0].seconds, advice.DEARER * 10.0 * 136 / 64)

    def test_the_most_samples_stood_in_the_way(self):
        made = take('moonray', [(90, 9.0, 30.0), (10, 40.0, 64.0)], 10.0, adaptive(most=64))
        found, _ = advice.recommend(made, False)
        self.assertEqual(changed(found), {'max_adaptive_samples': 1024})
        self.assertEqual(found[0].reason, 'A small part of the picture (10 %) is noisier than 10, the noise of a clean picture. It ran out of samples before it got there.')

    def test_more_than_it_needs(self):
        made = take('moonray', [(100, 3.0, 256.0)], 40.0, adaptive(target=3.0, least=64))
        # Its own Target Error, for a picture without a denoiser, is what someone set.
        self.assertEqual(advice.recommend(made, False)[0], [])
        found, _ = advice.recommend(made, True)
        wanted = changed(found)
        self.assertEqual((wanted['target_adaptive_error'], wanted['min_adaptive_samples']), (advice.DENOISED, advice.LEAST))

    def test_smart_render_stops_by_itself(self):
        made = take('moonray', [(100, 25.0, 12.0)], 5.0, dict(adaptive(), denoising={'engine': 'optix', 'smart': 'quality'}))
        found, note = advice.recommend(made, True)
        self.assertEqual((found, note), ([], 'Smart Render stops this render by itself, once it is clean enough for the denoiser.'))
        # For a picture without a denoiser it is in the way.
        self.assertEqual(changed(advice.recommend(made, False)[0])['smart_render'], 0)


class Else(unittest.TestCase):
    def test_many_lights(self):
        made = take('moonray', [(100, 9.0, 30.0)], 10.0, adaptive(), lights=59)
        found, _ = advice.recommend(made, False)
        self.assertEqual(changed(found), {'light_sampling_mode': index('light_sampling_mode', 1), 'light_sampling_quality': 0.0})
        self.assertIn('59 lights', found[0].reason)
        self.assertEqual(advice.recommend(take('moonray', [(100, 9.0, 30.0)], 10.0, adaptive(light_sampling_mode=1), lights=59), False)[0], [])
        self.assertEqual(advice.recommend(take('moonray', [(100, 9.0, 30.0)], 10.0, adaptive(), lights=15), False)[0], [])

    def test_lights_are_counted_whatever_made_them(self):
        self.assertEqual(takes.lights({'lights': [{}, {}], 'entities': [{'class': 'RectLight'}, {'class': 'VintageCamera'}, {'class': 'gone'}]}), 3)
        self.assertEqual(takes.lights({}), 0)

    def test_lone_bright_spots(self):
        across = up = 20
        noise = [8.0] * (across * up)
        for x, y in ((3, 3), (9, 4), (15, 7), (4, 12), (12, 15), (17, 17)):
            noise[y * across + x] = 90.0
        # (A bright edge is no stray.)
        for y in range(up):
            noise[y * across] = 90.0
        self.assertEqual(advice.strays(render_noise.Spots(across, up, noise, [16.0] * len(noise))), 6)
        for clamp, expected in ((0.0, True), (10.0, False)):
            made = take('moonray', [(1, 9.0, 30.0)], 10.0, adaptive(sample_clamping_value=clamp))
            made.spots = render_noise.Spots(across, up, noise, [30.0] * len(noise))
            found, _ = advice.recommend(made, False)
            self.assertEqual(any('sample_clamping_value' in dict(one.changes) for one in found), expected)

    def test_a_processor_held_back(self):
        made = take('xpu2', [(100, 9.5, 90.0)], 60.0, dict(xpu2(128, 20.0), threads=4))
        self.assertEqual(changed(advice.recommend(made, False, cores=12)[0]), {'threads': 0})
        self.assertEqual(advice.recommend(made, False)[0], [], 'not known how many there are')

    def test_what_nothing_can_be_said_of(self):
        self.assertIn('MoonLightIPR keeps no reading of its noise.', advice.recommend(take('moonlightipr', [(1, 9.0, 1.0)]), False)[1])
        # (MoonRay LS has a reading, shown on its card: that it has none must not be said of it.)
        found, said = advice.recommend(take('moonray_ls', [(1, 9.0, 1.0)]), False)
        self.assertEqual(found, [])
        self.assertIn('MoonRay LS is a quick look with samples of its own.', said)
        made = take('xpu2', [(1, 9.0, 1.0)])
        made.spots, made.measuring = None, True
        self.assertEqual(advice.recommend(made, False), ([], 'The noise of this render is being worked out.'))
        made.measuring = False
        self.assertEqual(advice.recommend(made, False), ([], 'There is no reading of this picture\'s noise. Press Render for one.'))
        made.trouble = 'The disk is full'
        self.assertEqual(advice.recommend(made, False), ([], 'The disk is full'))


class Said(unittest.TestCase):
    def setUp(self):
        self.made = take('xpu2', [(80, 24.0, 11.5), (20, 40.0, 11.5)], 2.9, xpu2())
        self.found = advice.recommend(self.made, False)[0][0]

    def test_setting_by_setting(self):
        said = advice.lines(self.made, self.found)
        self.assertEqual([(now, then) for _, now, then in said][-1], ('10', '20'))
        self.assertTrue(all(name.startswith('XPU2: ') for name, _, _ in said), said)

    def test_the_settings_it_is_put_into_stay_as_they_were(self):
        before = xpu2(samples=8)
        held = advice.apply(before, self.found)
        self.assertEqual((before['xpu2_generations']['samples'], held['xpu2_generations']['noise']), (8, 20.0))
        trial = take('xpu2', [(100, 9.0, 90.0)], 25.0, held)
        self.assertTrue(advice.made_with(trial, self.found))
        self.assertFalse(advice.made_with(self.made, self.found))

    def test_several_that_are_set_are_rendered_with_at_once(self):
        # Of a limit that two of them raise, the higher; the settings of both, once each.
        diffuse, mirror = advice.Advice([('max_diffuse_depth', 5), ('max_depth', 5)], 'a'), advice.Advice([('max_mirror_depth', 8), ('max_depth', 8)], 'b')
        both = advice.together([diffuse, mirror, self.found])
        self.assertEqual(changed([both]), dict(self.found.changes, max_diffuse_depth=5, max_depth=8, max_mirror_depth=8))
        # What was expected of one is not said of all of them.
        self.assertEqual((both.seconds, both.noise, advice.expected(self.made, both)), (None, None, ''))
        made = take('xpu2', [(100, 9.0, 90.0)], 25.0, advice.apply(self.made.settings, both))
        self.assertEqual([advice.made_with(made, one) for one in (both, self.found, mirror)], [True, True, True])
        self.assertFalse(advice.made_with(made, diffuse), 'its Total is another one\'s')
        # One alone is itself, with what is expected of it.
        self.assertIs(advice.together([self.found]), self.found)

    def test_the_pane_each_stands_in(self):
        # Many lights are said with the lights; what a picture's samples need, with the samples.
        found = advice.recommend(take('moonray', [(100, 20.0, 64.0)], 10.0, stored(samples=8), lights=40), False)[0]
        self.assertEqual([[key for key, _ in one.changes][0] for one in advice.of('scene', found)], ['light_sampling_mode'])
        self.assertEqual([[key for key, _ in one.changes][0] for one in advice.of('samples', found)], ['sampling_mode'])

    def test_what_tells_one_from_another(self):
        again = advice.recommend(self.made, False)[0][0]
        self.assertIsNot(again, self.found)
        self.assertEqual(advice.mark(again), advice.mark(self.found))
        self.assertNotEqual(advice.mark(advice.recommend(self.made, True)[0][0]), advice.mark(self.found))

    def test_what_is_expected_and_what_came_of_it(self):
        self.assertRegex(advice.expected(self.made, self.found), r'^Expected: \d+ s instead of 2\.9 s; noise \d+ instead of 28\.$')
        trial = take('xpu2', [(100, 9.0, 90.0)], self.found.seconds * 1.1, advice.apply(self.made.settings, self.found), number=2)
        self.assertRegex(advice.outcome(self.made, trial, self.found), r'^It took \d+ s instead of 2\.9 s; noise 9 instead of 28, at the worst spot 9 instead of 40\.$')
        trial.seconds = self.found.seconds * 2
        self.assertIn(' About %s was expected.' % takes.time_words(self.found.seconds), advice.outcome(self.made, trial, self.found))
        trial.size = (320, 180)
        self.assertEqual(advice.outcome(self.made, trial, self.found), 'It has noise 9 instead of 28, at the worst spot 9 instead of 40.')
        self.assertEqual(advice.outcome(self.made, take('xpu2', [(1, NAN, 1.0)], None), self.found), '')


if __name__ == '__main__':
    unittest.main()

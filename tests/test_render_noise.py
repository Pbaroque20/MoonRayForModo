# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""How noisy a finished render is (render_noise), for the preview window's takes: what is asked of each renderer for it, the scene
text that asks it, and the noise worked out of the picture and the renderer's own readings, against the same sums made here one
pixel at a time."""
import array
import math
import random
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tests'))
from moonray_modo import native, outputs, rdla, render_noise  # noqa: E402
from test_compatibility_035 import scene  # noqa: E402
from test_filter_over_denoised import functions  # noqa: E402

RUNTIME = ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime'
UNIFORM, ADAPTIVE = {'render_settings': {'sampling_mode': 0}}, {'render_settings': {'sampling_mode': 2}}


class Asked(unittest.TestCase):
    def test_how_each_render_is_asked(self):
        plain = {'beauty': {'result': 0}}
        self.assertEqual(render_noise.plan(ADAPTIVE, plain), 'beside')
        self.assertEqual(render_noise.plan(UNIFORM, plain), 'resumable')
        # A render that may be resumed writes these otherwise: the scene's own outputs come first.
        for changed in ({'result': 9}, {'result': 5, 'math_filter': 5}):
            self.assertIsNone(render_noise.plan(UNIFORM, dict(plain, other=changed)))
            self.assertEqual(render_noise.plan(ADAPTIVE, dict(plain, other=changed)), 'beside')
            self.assertEqual(render_noise.plan(UNIFORM, dict(plain, other=changed), xpu2=True), 'beside', 'XPU2 has both halves of any render')

    def test_what_the_readings_can_tell(self):
        self.assertTrue(render_noise.tells_noise('resumable', UNIFORM))
        self.assertTrue(render_noise.tells_noise('beside', ADAPTIVE))
        self.assertTrue(render_noise.tells_noise('beside', UNIFORM, xpu2=True))
        self.assertFalse(render_noise.tells_noise('beside', UNIFORM), 'asked of XPU2, rendered by MoonRay')

    def test_the_scene_asks_for_them_only_for_a_preview_that_ends(self):
        value = dict(scene(), _readings={'file': 'C:\\pictures\\one.readings.exr', 'how': 'beside'})
        text = rdla.scene_text(value)
        self.assertIn('RenderOutput("/modo/readings/weight") {\n  ["file_name"] = "C:/pictures/one.readings.exr",', text)
        self.assertIn('RenderOutput("/modo/readings/beauty_aux") {', text)
        self.assertNotIn('alpha_aux', text)
        self.assertNotIn('resumable_output', text)
        resumed = rdla.scene_text(dict(value, _readings=dict(value['_readings'], how='resumable')))
        self.assertIn('  ["resumable_output"] = true,', resumed)
        self.assertIn('RenderOutput("/modo/readings/alpha_aux") {', resumed)
        self.assertNotIn('/modo/readings/', rdla.scene_text(dict(scene())))
        self.assertNotIn('/modo/readings/', rdla.scene_text(value, 16, 16, 1, output_file='C:/out.exr'), 'a render to files is as it is asked')

    def test_which_renders_the_window_asks_it_of(self):
        ask = functions('render.py', '_ask_readings', outputs=SimpleNamespace(preview=lambda snapshot: {'beauty': {'result': 0}}))['_ask_readings']

        def asked(passes=(), output=None, linear=False, **snapshot):
            renderer = SimpleNamespace(passes=list(passes), current_base=Path('C:/pictures/one'), readings='before')
            snapshot = dict(ADAPTIVE, _readings='before', **snapshot)
            ask(renderer, {'output': output, 'linear_preview': linear}, snapshot)
            self.assertEqual(renderer.readings, snapshot.get('_readings', renderer.readings))
            return renderer.readings
        self.assertEqual(asked(), {'file': str(Path('C:/pictures/one.readings.exr')), 'how': 'beside'})
        for other in (dict(_realtime=True), dict(_draft=True), dict(_drag=True), dict(output='C:/out.exr'), dict(linear=True), dict(passes=[4])):
            self.assertIsNone(asked(**other), other)
        # Safe Denoising saves a file that has the same in it: nothing more is asked.
        self.assertEqual(asked(_safe={'data': 'C:/pictures/one.resume-data.exr'}), {'file': 'C:/pictures/one.resume-data.exr', 'how': 'resumable'})


class Figures(unittest.TestCase):
    def test_noise_over_the_spots_and_at_the_worst(self):
        # (The error of a spot's pixels, how many of them could be compared and the light in the half kept apart; their samples
        # and how many had any.)
        found = render_noise.figures([64 * 3.0, 64, 9.0, 32 * 4.0, 32, 0], [64 * 16, 64, 0, 32 * 8, 32, 0])
        self.assertAlmostEqual(found['noise'], math.sqrt((9 + 16) / 2))
        self.assertAlmostEqual(found['worst'], 4.0)
        self.assertAlmostEqual(found['samples'], (64 * 16 + 32 * 8) / 96)

    def test_a_spot_with_nothing_to_compare_says_nothing(self):
        self.assertEqual(render_noise.figures([0, 0, 0, float('nan'), 64, 1], [64, 64, 0, 64, 64, 0]), {'noise': None, 'worst': None, 'samples': 1.0}, 'one sample a pixel')
        self.assertEqual(render_noise.figures([0, 0, 0, 64 * 2.0, 64, 1], [0, 0, 0, 64 * 4, 64, 0]), {'noise': 2.0, 'worst': 2.0, 'samples': 4.0}, 'outside a region')
        self.assertEqual(render_noise.figures([0, 0, 0], [0, 0, 0]), {'noise': None, 'worst': None, 'samples': None})
        self.assertEqual(render_noise.figures([64 * 90.0, 64, 0], [64 * 19, 64, 0]), {'noise': None, 'worst': None, 'samples': 19.0}, 'XPU2, stopped')

    def test_each_spot_for_itself(self):
        # Two across and two up, the bottom row first; the second had one sample a pixel, the last none at all.
        found = render_noise.by_spot(2, 2, [64 * 3.0, 64, 9.0, 0, 0, 0, 32 * 4.0, 32, 0, 0, 0, 0], [64 * 16, 64, 0, 64, 64, 0, 32 * 8, 32, 0, 0, 0, 0])
        self.assertEqual((found.across, found.up), (2, 2))
        self.assertEqual([found.noise[0], found.noise[2]], [3.0, 4.0])
        self.assertTrue(math.isnan(found.noise[1]) and math.isnan(found.noise[3]))
        self.assertEqual(list(found.samples), [16.0, 1.0, 8.0, 0.0])
        self.assertIsNone(render_noise.by_spot(1, 1, [64 * 90.0, 64, 0], [64 * 19, 64, 0]), 'nothing in the half kept apart')

    def test_the_small_picture_is_read_as_it_is_written(self):
        numbers = array.array('f', range(12))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'spots.pfm'
            for scale, order in ((-1.0, '<'), (1.0, '>')):
                path.write_bytes(b'PF\n2 2\n%g\n' % scale + struct.pack(order + '12f', *numbers))
                self.assertEqual(render_noise.read_spots(path), (2, 2, numbers))
            path.write_bytes(b'Pf\n2 2\n-1\n' + bytes(16))
            with self.assertRaises(ValueError):
                render_noise.read_spots(path)


def reckoned(width, height, beauty, odd, counts):
    """The same, a pixel at a time: rows from the top; odd is the sum of every second sample divided by all of them."""
    luma = lambda colour: 0.299 * colour[0] + 0.587 * colour[1] + 0.114 * colour[2]
    spots, had = {}, [n for n in counts if n]
    for place, (seen, half, n) in enumerate(zip(beauty, odd, counts)):
        x, y = place % width, height - 1 - place // width
        kept = n // 2
        if not kept:
            continue
        apart = [abs((b * n - o * n) / (n - kept) - o * n / kept) for b, o in zip(seen, half)]
        errors = spots.setdefault((x // 8, y // 8), [0.0, 0])
        errors[0] += luma(apart) / math.sqrt(luma(seen)) * render_noise.UNIT
        errors[1] += 1
    noise = [error / pixels for error, pixels in spots.values()]
    return {'noise': math.sqrt(sum(one * one for one in noise) / len(noise)), 'worst': max(noise), 'samples': sum(had) / len(had)}


@unittest.skipUnless((RUNTIME / 'oiiotool.exe').is_file(), 'needs the kit runtime')
class Measured(unittest.TestCase):
    """A picture of 21 by 13, no whole number of spots either way, with another count of samples at each pixel."""
    WIDTH, HEIGHT = 21, 13

    def picture(self, folder, least, most, empty=(), stopped=False):
        chance = random.Random(4)
        pixels = self.WIDTH * self.HEIGHT
        counts = [0 if place in empty else chance.randint(least, most) for place in range(pixels)]
        beauty, odd = [], []
        for n in counts:
            samples = [[chance.uniform(0.05, 1.5) for _ in range(3)] for _ in range(n)]
            beauty.append([sum(one[c] for one in samples) / n if n else 0.0 for c in range(3)])
            odd.append([sum(one[c] for one in samples[1::2]) / n if n and not stopped else 0.0 for c in range(3)])

        def pfm(name, rows):
            path = folder / name
            turned = [value for y in reversed(range(self.HEIGHT)) for value in rows[y * self.WIDTH:(y + 1) * self.WIDTH]]
            path.write_bytes(b'PF\n%d %d\n-1.0\n' % (self.WIDTH, self.HEIGHT) + b''.join(struct.pack('<3f', *value) for value in turned))
            return str(path)

        def tool(*arguments):
            subprocess.run([str(RUNTIME / 'oiiotool.exe')] + list(arguments), env=native.environment(RUNTIME), check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        shown, readings = folder / 'beauty.exr', folder / 'readings.exr'
        tool(pfm('beauty.pfm', beauty), '--ch', 'R,G,B', '-d', 'float', '-o', str(shown))
        tool(pfm('weight.pfm', [[n] * 3 for n in counts]), '--ch', '0', pfm('odd.pfm', odd), '--chappend', '--chnames',
             'weight,beauty_aux.R,beauty_aux.G,beauty_aux.B', '-d', 'float', '-o', str(readings))
        return shown, readings, reckoned(self.WIDTH, self.HEIGHT, beauty, odd, counts)

    def compared(self, least, most, **more):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            shown, readings, wanted = self.picture(folder, least, most, **more)
            (folder / 'made').mkdir()
            heard = []
            found = render_noise.measure(RUNTIME, shown, readings, self.WIDTH, self.HEIGHT, folder / 'made', native.environment(RUNTIME), heard.append)
            self.assertEqual(len(heard), 1, 'the process, told so that it can be ended')
        for name in wanted:
            self.assertAlmostEqual(found[name] / wanted[name], 1.0, delta=2e-3, msg=name)
        # Spot by spot: three across and two up, and the figures are made of them.
        spots, told = found['spots'], [value for value in found['spots'].noise if value == value]
        self.assertEqual((spots.across, spots.up, len(spots.noise), len(spots.samples)), (3, 2, 6, 6))
        self.assertAlmostEqual(math.sqrt(sum(value * value for value in told) / len(told)) / wanted['noise'], 1.0, delta=2e-3)
        self.assertAlmostEqual(max(told) / wanted['worst'], 1.0, delta=2e-3)

    def test_as_reckoned_a_pixel_at_a_time(self):
        self.compared(2, 37)

    def test_with_one_sample_here_and_none_there(self):
        # (A region's surroundings have none, nor do the pixels a render left out.)
        self.compared(1, 5, empty=set(range(0, 60)))

    def test_a_picture_with_nothing_in_the_half_kept_apart_has_samples_and_no_noise(self):
        # As XPU2 writes one it was stopped in before it knew the halves of most pixels: 38 samples were said to have a noise of
        # 270, where the same scene rendered to its end had 76 at 22.
        with tempfile.TemporaryDirectory() as folder:
            shown, readings, wanted = self.picture(Path(folder), 5, 19, stopped=True)
            found = render_noise.measure(RUNTIME, shown, readings, self.WIDTH, self.HEIGHT, folder, native.environment(RUNTIME))
        self.assertEqual((found['noise'], found['worst']), (None, None))
        self.assertAlmostEqual(found['samples'] / wanted['samples'], 1.0, delta=2e-3)

    def test_what_cannot_be_read_is_said(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError, 'could not be worked out'):
                render_noise.measure(RUNTIME, Path(folder) / 'none.exr', Path(folder) / 'none.exr', 8, 8, folder, native.environment(RUNTIME))


if __name__ == '__main__':
    unittest.main()

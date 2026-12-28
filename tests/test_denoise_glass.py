# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A picture taken through a dwVintageCamera's glass, denoised with OptiX: its albedo guide, which the lens's haze makes
noisy, is cleaned first, but only where it is noisy (the user, 2026-12-27: "the black area of the coffeemachine has subtle
black squares"). A texture's own figure in it stays, and pictures through other cameras are denoised as they were."""
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import denoising, native, postprocess  # noqa: E402

RUNTIME = pathlib.Path(os.environ.get('MOONRAY_TEST_RUNTIME') or ROOT / 'runtime/release-0.5.5.1')
OIIOTOOL = RUNTIME / 'oiiotool.exe'


def through(name, **parameters):
    return {'entities': [{'identity': 'c1', 'name': 'Camera', 'class': name, 'parameters': dict(parameters, modo_render_camera=True)}]}


class Steps(unittest.TestCase):
    def steps(self, engine='optix', glass=True, switch=True, **guides):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(native, 'denoise_clean_guides', lambda: switch):
            runtime = pathlib.Path(folder)
            for name in ('denoise.exe', 'oiiotool.exe'):
                (runtime / name).write_bytes(b'')
            return denoising.jobs(runtime, runtime / 'beauty.exr', runtime / 'result', engine, dict({'albedo': 'a.exr', 'normal': 'n.exr'}, **guides),
                                  'some', glass=glass)

    @staticmethod
    def guide_of(steps):
        """The albedo each denoising of a picture is given."""
        return [step[1][step[1].index('-albedo') + 1] for step in steps if pathlib.Path(step[0]).name == 'denoise.exe' and '-albedo' in step[1]]

    def test_the_guide_is_denoised_alone_and_the_picture_with_what_came_of_it(self):
        steps = self.steps()
        alone = [step for step in steps if pathlib.Path(step[0]).name == 'denoise.exe' and '-albedo' not in step[1]]
        self.assertEqual(len(alone), 1)
        self.assertNotIn('-normals', alone[0][1])
        self.assertEqual(self.guide_of(steps), [next(str(step[2]) for step in steps if str(step[2]).endswith('.denoise-guide-used.exr'))])
        self.assertTrue(str(steps[-1][2]).endswith('.denoised.exr'))
        self.assertEqual(len({str(step[2]) for step in steps}), len(steps))

    def test_the_rest_is_denoised_as_it_was(self):
        for how in (dict(glass=False), dict(engine='oidn_cpu'), dict(switch=False)):
            with self.subTest(how):
                steps = self.steps(**how)
                self.assertEqual(self.guide_of(steps), ['a.exr'])
                self.assertFalse(any('denoise-guide' in str(step[2]) for step in steps))

    def test_with_flakes_both_denoisings_have_the_cleaned_guide(self):
        guides = self.guide_of(self.steps(flakes='k.exr'))
        self.assertEqual(len(guides), 2)
        self.assertTrue(all(guide.endswith('.denoise-guide-used.exr') for guide in guides))

    def test_fur_keeps_its_guide_as_rendered(self):
        used = next(step for step in self.steps(fine='f.exr') if str(step[2]).endswith('.denoise-guide-used.exr'))
        self.assertIn('f.exr', used[1])


class Glass(unittest.TestCase):
    def test_a_vintage_lens_that_is_traced(self):
        self.assertTrue(denoising.through_glass(through('VintageCamera', dof=True)))
        self.assertFalse(denoising.through_glass(through('VintageCamera', dof=False)))
        self.assertFalse(denoising.through_glass(through('PerspectiveCamera', dof=True)))
        self.assertFalse(denoising.through_glass({}))

    def test_a_frame_denoised_later_knows_it(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = pathlib.Path(folder)
            for name in ('frame.exr', 'a.exr', 'n.exr'):
                (folder / name).write_bytes(name.encode())
            for glass in (True, False):
                postprocess.preserve(folder / 'frame.exr', {'albedo': folder / 'a.exr', 'normal': folder / 'n.exr'}, 'optix', glass)
                self.assertIs(postprocess.through_glass(folder / 'frame.exr'), glass)
                self.assertEqual(sorted(postprocess.recover(folder / 'frame.exr', 'optix')), ['albedo', 'normal'])

    def test_every_denoising_is_told(self):
        source = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
        self.assertIn("glass=denoising.through_glass(frame.get('snapshot',{}))", (source / 'cached_denoise.py').read_text(encoding='utf-8'))
        render = (source / 'render.py').read_text(encoding='utf-8')
        self.assertIn('glass=denoising.through_glass(snapshot))', render)
        self.assertIn("denoising.through_glass(self.active['snapshot']))", render)
        self.assertIn("alpha,through_glass(output))", render)


@unittest.skipUnless(OIIOTOOL.is_file(), 'needs the runtime oiiotool')
class Mask(unittest.TestCase):
    """The step that puts the guide together, on made guides: a black thing whose guide holds other things' albedo now and
    then, beside wood whose figure the cleaning blurred."""
    W, H = 96, 48

    def exr(self, folder, name, at):
        path = pathlib.Path(folder) / (name + '.pfm')
        import array
        rows = array.array('f', [v for y in reversed(range(self.H)) for x in range(self.W) for v in [at(x, y)] * 3])
        path.write_bytes(b'PF\n%d %d\n-1.0\n' % (self.W, self.H) + rows.tobytes())
        return path

    def test_cleaned_where_noisy_and_kept_where_it_is_a_texture(self):
        import array
        dice = [((x * 7919 + y * 104729) * 2654435761 >> 7) % 1000 / 1000 for y in range(self.H) for x in range(self.W)]
        noisy = lambda x, y: .05 + (.45 if dice[y * self.W + x] < .1 else 0.0)
        wood = lambda x, y: .30 + (.008 if (x + y) % 2 else -.008)
        with tempfile.TemporaryDirectory() as folder:
            folder = pathlib.Path(folder)
            (folder / 'denoise.exe').write_bytes(b'')
            albedo = self.exr(folder, 'albedo', lambda x, y: noisy(x, y) if x < 48 else wood(x, y))
            steps = denoising.cleaned_guide(folder / 'denoise.exe', OIIOTOOL, folder / 'result', {'albedo': str(albedo)})
            env = native.environment(RUNTIME)
            run = lambda step: subprocess.run([str(step[0])] + step[1], env=env, check=True, capture_output=True)
            run(steps[0])
            # What the denoiser makes of it: each side even.
            clean = self.exr(folder, 'clean', lambda x, y: .095 if x < 48 else .30)
            subprocess.run([str(OIIOTOOL), str(clean), '--ch', '0,1,2', '--chnames', 'R,G,B', '-d', 'float', '-o', str(steps[1][2])], env=env, check=True, capture_output=True)
            run(steps[2])
            out = folder / 'used.pfm'
            subprocess.run([str(OIIOTOOL), str(steps[2][2]), '--ch', 'R,G,B', '-d', 'float', '-o', str(out)], env=env, check=True, capture_output=True)
            data = out.read_bytes()
        at = 0
        for _ in range(3):
            at = data.index(b'\n', at) + 1
        used = array.array('f')
        used.frombytes(data[at:])
        value = lambda x, y: used[((self.H - 1 - y) * self.W + x) * 3]
        for y in range(6, self.H - 6):
            for x in range(4, 36):
                self.assertAlmostEqual(value(x, y), .095, places=4)       # the noise is gone
            for x in range(60, self.W - 4):
                self.assertAlmostEqual(value(x, y), wood(x, y), places=4)  # the figure is as rendered


if __name__ == '__main__':
    unittest.main()

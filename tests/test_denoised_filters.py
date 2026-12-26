# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Display filters over the denoised beauty (denoised_filters): a dwVintageFilter's grain laid over the denoised
picture, not developed from the noise. The user, 2026-12-22: "treat denoiser prior to the film grain when vintage
filter is applied", "the denoiser shouldn't denoise that grain". The scene the filter program loads is checked as text;
with a runtime that has the program, a render's Film channels are made again from its own beauty, bit for bit."""
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import denoised_filters, entities, rdla  # noqa: E402

FILM = {'identity': 'film1', 'name': 'Film', 'class': 'VintageFilter',
        'parameters': {'input': 'Beauty', 'grain': 0.12, 'halation': 1.0, 'stock': 1, 'grain_motion': 1, 'grain_period': 2}}
GREY = {'identity': 'grey1', 'name': 'Grey', 'class': 'ColorCorrectDisplayFilter', 'parameters': {'input': 'Beauty', 'saturation': 0.0}}
ON_GREY = {'identity': 'film2', 'name': 'Film on grey', 'class': 'VintageFilter', 'parameters': {'input': 'Grey', 'stock': 2}}
TOON = {'identity': 'toon1', 'name': 'Toon', 'class': 'ToonDisplayFilter',
        'parameters': {'input_albedo': 'Albedo', 'input_depth': 'Camera depth', 'input_diffuse': 'Direct diffuse',
                       'input_glossy': 'Direct glossy', 'input_normal': 'Shading normal'}}
DOF = {'identity': 'dof1', 'name': 'Blur', 'class': 'DofDisplayFilter', 'parameters': {'input': 'Beauty', 'depth': 'Camera depth'}}


def scene(*filters, **extra):
    result = {'camera': {'matrix': rdla.IDENTITY, 'focal_mm': 35, 'film_mm': 24.0}, 'meshes': [], 'entities': list(filters)}
    result.update(extra)
    return result


def key(entity):
    return entities.filter_key(entity)


class Choice(unittest.TestCase):
    def test_a_filter_reading_the_beauty_is_made_again(self):
        self.assertEqual(denoised_filters.remade(scene(FILM)), [key(FILM)])

    def test_through_another_filter_too(self):
        self.assertEqual(sorted(denoised_filters.remade(scene(GREY, ON_GREY))), sorted([key(GREY), key(ON_GREY)]))

    def test_a_filter_without_the_beauty_keeps_the_render_picture(self):
        self.assertEqual(denoised_filters.remade(scene(TOON)), [])
        self.assertEqual(denoised_filters.remade(scene(TOON), others=True), [])

    def test_one_reading_another_output_needs_the_render_inputs(self):
        self.assertEqual(denoised_filters.remade(scene(DOF)), [])
        self.assertEqual(denoised_filters.remade(scene(DOF), others=True), [key(DOF)])
        self.assertTrue(denoised_filters.reads_others(scene(DOF)))
        self.assertFalse(denoised_filters.reads_others(scene(FILM)))

    def test_sources_follow_chains(self):
        found = denoised_filters.sources(scene(GREY, ON_GREY, DOF))
        self.assertEqual(found[key(ON_GREY)], {'Beauty'})
        self.assertEqual(found[key(DOF)], {'Beauty', 'Camera depth'})


class SceneText(unittest.TestCase):
    def test_the_camera_film_frame_and_scale_as_the_render_has_them(self):
        text = denoised_filters.scene_text(scene(FILM, frame=7), 160, 90, [key(FILM)])
        # The film's width is the filter's own: nothing that runs the filters has to read a camera.
        self.assertIn('["film_width_mm"] = 24,', text)
        self.assertNotIn('Camera(', text)
        self.assertIn('["frame"] = 7,', text)
        self.assertIn('["scene_scale"] = 1,', text)
        self.assertIn('["image_width"] = 160,', text)
        self.assertIn('["image_height"] = 90,', text)
        self.assertIn('VintageFilter("/modo/entity/film1")', text)
        self.assertIn('RenderOutput("/modo/displayfilter/input/Beauty") {', text)
        self.assertIn('RenderOutput("/modo/denoised/%s") {\n  ["result"] = 15,\n  ["display_filter"] = VintageFilter("/modo/entity/film1"),' % key(FILM), text)
        self.assertNotIn('aperture_window', text)

    def test_an_orthographic_camera_has_no_film_for_the_grain(self):
        text = denoised_filters.scene_text(scene(FILM, camera={'matrix': rdla.IDENTITY, 'projection': 'ortho', 'ortho_width': 2}), 64, 64, [key(FILM)])
        self.assertNotIn('film_width_mm', text)

    def test_a_camera_item_rendered_through_gives_its_own_film(self):
        camera = {'identity': 'cam1', 'name': 'Helios', 'class': 'VintageCamera', 'parameters': {'modo_render_camera': True, 'film_width_aperture': 18.0}}
        text = denoised_filters.scene_text(scene(FILM, camera), 64, 64, [key(FILM)])
        self.assertIn('["film_width_mm"] = 18,', text)

    def test_a_film_width_set_by_hand_is_kept(self):
        own = dict(FILM, parameters=dict(FILM['parameters'], film_width_mm=56.0))
        self.assertIn('["film_width_mm"] = 56,', denoised_filters.scene_text(scene(own), 64, 64, [key(own)]))

    def test_the_render_and_xpu2_have_it_too(self):
        text = rdla.scene_text(scene(FILM), output_file='final.exr')
        self.assertIn('["film_width_mm"] = 24,', text)

    def test_a_depth_of_field_filter_is_told_the_lens(self):
        # It reads the camera by default, and ended XPU2 and the filter program, which have none ("Assertion `camera'").
        camera = {'matrix': rdla.IDENTITY, 'focal_mm': 35, 'film_mm': 24.0, 'f_stop': 1.4, 'focus_distance': 3.25}
        for text in (denoised_filters.scene_text(scene(DOF, camera=camera), 64, 64, [key(DOF)]),
                     rdla.scene_text(scene(DOF, camera=camera), output_file='final.exr')):
            for line in ('["use_camera_attributes"] = false,', '["focal_length"] = 35,', '["aperture"] = 1.3999', '["focus_distance"] = 3.25,'):
                self.assertIn(line.replace('1.3999', '1.4'), text)

    def test_a_prime_gives_it_its_focal_length(self):
        camera = {'identity': 'cam1', 'name': 'Helios', 'class': 'VintageCamera', 'parameters': {'modo_render_camera': True, 'dof_aperture': 2.8}}
        text = denoised_filters.scene_text(scene(DOF, camera), 64, 64, [key(DOF)])
        self.assertIn('["focal_length"] = %g,' % entities.vintage_prime(0)[1], text)
        self.assertIn('["aperture"] = 2.8,', text)

    def test_its_own_lens_or_a_camera_without_one_leaves_its_settings(self):
        own = dict(DOF, parameters=dict(DOF['parameters'], use_camera_attributes=False, aperture=5.6))
        self.assertIn('["aperture"] = 5.6,', denoised_filters.scene_text(scene(own), 64, 64, [key(own)]))
        text = denoised_filters.scene_text(scene(DOF, camera={'matrix': rdla.IDENTITY, 'projection': 'ortho', 'ortho_width': 2}), 64, 64, [key(DOF)])
        self.assertIn('["use_camera_attributes"] = false,', text)
        self.assertNotIn('["focal_length"]', text)

    def test_a_render_saved_with_overscan_has_its_windows(self):
        snapshot = scene(FILM)
        snapshot['camera']['overscan'] = 1.25
        text = denoised_filters.scene_text(snapshot, 160, 90, [key(FILM)], output_file='shot.exr')
        self.assertIn('["aperture_window"] = {0, 0, 160, 90},', text)
        self.assertIn('["region_window"] = {-20, -11, 180, 101},', text)

    def test_only_the_buffers_asked_for_are_outputs(self):
        text = denoised_filters.scene_text(scene(GREY, ON_GREY), 64, 64, [key(ON_GREY)])
        self.assertIn('ColorCorrectDisplayFilter("/modo/entity/grey1")', text)
        self.assertNotIn('RenderOutput("/modo/denoised/%s")' % key(GREY), text)


class Arguments(unittest.TestCase):
    def test_the_beauty_is_the_denoised_picture_and_the_rest_the_render_inputs(self):
        snapshot = scene(DOF)
        args = denoised_filters.arguments(snapshot, 'f.rdla', 'denoised.exr', 'inputs.exr', {key(DOF): 'out.exr'})
        names = entities.filter_inputs(snapshot)
        self.assertEqual(args[0], 'f.rdla')
        beauty = names.index('Beauty')
        depth = names.index('Camera depth')
        self.assertIn(['--input', '/modo/displayfilter/input/Beauty', 'denoised.exr', '-'], [args[i:i + 4] for i in range(len(args))])
        self.assertIn(['--input', '/modo/displayfilter/input/Camera depth', 'inputs.exr', 'input%d' % depth],
                      [args[i:i + 4] for i in range(len(args))])
        self.assertNotIn('input%d' % beauty, args)
        self.assertEqual(args[-3:], ['--output', '/modo/denoised/' + key(DOF), 'out.exr'])

    def test_without_the_render_inputs_only_the_beauty(self):
        args = denoised_filters.arguments(scene(DOF), 'f.rdla', 'd.exr', None, {key(DOF): 'o.exr'})
        self.assertEqual(args.count('--input'), 1)


class Saved(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.runtime = self.root / 'runtime'
        self.runtime.mkdir()

    def tearDown(self):
        self.folder.cleanup()

    def test_a_runtime_without_the_program_adds_nothing(self):
        self.assertEqual(denoised_filters.saved_steps(self.runtime, scene(FILM), 64, 64, self.root / 'd.exr', None, self.root / 'base', 'shot.exr'), [])

    def test_the_film_goes_into_the_denoised_file_under_its_channels(self):
        (self.runtime / denoised_filters.PROGRAM).write_bytes(b'')
        denoised = self.root / 'base.denoised.exr'
        steps = denoised_filters.saved_steps(self.runtime, scene(FILM), 64, 64, denoised, self.root / 'inputs.exr', self.root / 'base', 'shot.exr')
        self.assertEqual([Path(step[0]).name for step in steps], [denoised_filters.PROGRAM, 'oiiotool.exe'])
        # Each may fail and leave the denoised picture standing.
        self.assertTrue(all(len(step) == 4 and step[3] == denoised for step in steps))
        merge = steps[-1][1]
        self.assertEqual(merge[:2], ['--no-autopremult', str(denoised)])
        self.assertIn('Film.R,Film.G,Film.B', merge)
        self.assertTrue((self.root / 'base.denoised-filters.rdla').is_file())
        self.assertEqual(steps[-1][2], self.root / 'base.denoised-filters.exr')

    def test_none_when_no_filter_reads_the_beauty(self):
        (self.runtime / denoised_filters.PROGRAM).write_bytes(b'')
        self.assertEqual(denoised_filters.saved_steps(self.runtime, scene(TOON), 64, 64, self.root / 'd.exr', None, self.root / 'base', 'shot.exr'), [])


class Size(unittest.TestCase):
    def test_pfm_and_exr_headers(self):
        with tempfile.TemporaryDirectory() as folder:
            pfm = Path(folder) / 'a.pfm'
            pfm.write_bytes(b'PF\n12 7\n-1.0\n' + b'\0' * 12 * 7 * 12)
            self.assertEqual(denoised_filters.size(pfm), (12, 7))
            exr = Path(folder) / 'a.exr'
            window = struct.pack('<4i', -3, -2, 16, 9)
            exr.write_bytes(b'\x76\x2f\x31\x01' + struct.pack('<i', 2) + b'channels\0chlist\0' + struct.pack('<i', 1) + b'\0'
                            + b'dataWindow\0box2i\0' + struct.pack('<i', 16) + window + b'\0')
            self.assertEqual(denoised_filters.size(exr), (20, 12))
            self.assertIsNone(denoised_filters.size(Path(folder) / 'missing.exr'))


def runtime_with_program():
    """A runtime that has the program and dwVintageFilter, for the render check."""
    for candidate in (os.environ.get('MOONRAY_TEST_RUNTIME'), ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime',
                      ROOT / 'runtime/native-avx'):
        if candidate and (Path(candidate) / denoised_filters.PROGRAM).is_file() and (Path(candidate) / 'VintageFilter.so').is_file():
            return Path(candidate)
    return None


@unittest.skipIf(runtime_with_program() is None, 'No runtime with modo_display_filters.exe and dwVintageFilter')
class Render(unittest.TestCase):
    # A picture of whole tiles: MoonRay rounds its size up to a multiple of 8 and gives a filter the empty rows as picture,
    # darkening a blur by the top and right edges; the program stops at the picture's edge (as XPU2 does).
    WIDTH, HEIGHT = 96, 56

    def test_the_filter_scene_gives_moonray_film_from_the_same_beauty(self):
        self.same(FILM)

    def test_and_a_glow_as_wide_as_the_picture(self):
        # The halation read from a window about each tile, and from the whole picture (wider than 16 pixels).
        for halation in (400.0, 1000.0):
            self.same(dict(FILM, parameters=dict(FILM['parameters'], halation_um=halation, film_width_mm=12.0)), light=2.0)

    def test_and_its_depth_of_field_from_the_same_beauty_and_depth(self):
        # MoonRay's own is made by the filter reading its camera, as MoonRay has it. It takes the f-stop for the aperture's
        # width in mm: a blur this small a picture shows needs a huge one.
        self.same(DOF, lambda text: re.sub(r'\["use_camera_attributes"\] = false,', '["use_camera_attributes"] = true,', text))

    def test_the_kodak_stocks_are_those_of_stocks_py(self):
        # The plug-in's colours against develop(), whose reds and skin test_vintage_camera checks. A runtime with the plug-in from
        # before 2026-12-24 fails here: its reds are orange.
        import random
        sys.path.insert(0, str(ROOT / 'vintage'))
        import stocks
        from moonray_modo import native
        runtime, chance = runtime_with_program(), random.Random(7)
        pixels = [tuple(10 ** chance.uniform(-3, 1.5) * chance.random() ** 3 for _ in range(3)) for _ in range(self.WIDTH * self.HEIGHT)]
        films = {key(film): index for index, film in enumerate(dict(FILM, identity='stock%d' % number, parameters={
            'input': 'Beauty', 'stock': number, 'grain': 0.0, 'halation': 0.0}) for number in (3, 4, 5))}
        snapshot = scene(*(dict(FILM, identity='stock%d' % number, name='Stock %d' % number, parameters={
            'input': 'Beauty', 'stock': number, 'grain': 0.0, 'halation': 0.0}) for number in (3, 4, 5)))
        with tempfile.TemporaryDirectory() as folder:
            beauty = Path(folder) / 'beauty.pfm'
            beauty.write_bytes(b'PF\n%d %d\n-1.0\n' % (self.WIDTH, self.HEIGHT) + struct.pack('<%df' % (3 * len(pixels)), *(v for rgb in pixels for v in rgb)))
            jobs, targets = denoised_filters.steps(runtime, snapshot, self.WIDTH, self.HEIGHT, beauty, None, folder, list(films))
            targets = {name: path.with_suffix('.pfm') for name, path in targets.items()}
            for tool, args, _ in jobs:
                done = subprocess.run([str(tool)] + [str(a)[:-4] + '.pfm' if str(a).endswith('.exr') else str(a) for a in args], env=native.environment(runtime),
                                      capture_output=True, text=True, timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                self.assertEqual(done.returncode, 0, done.stdout[-600:] + done.stderr[-600:])
            for name, index in films.items():
                made = struct.unpack('<%df' % (3 * len(pixels)), targets[name].read_bytes()[-12 * len(pixels):])
                for at in range(0, len(pixels), 7):
                    for got, want in zip(made[3 * at:3 * at + 3], stocks.develop(pixels[at], index)):
                        self.assertAlmostEqual(got, want, 5, (name, pixels[at]))

    def same(self, film, as_moonray=lambda text: text, light=0.15):
        from moonray_modo import native
        runtime = runtime_with_program()
        env = native.environment(runtime)
        (ROOT / 'test-results').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(ROOT / 'test-results')) as folder:
            folder = Path(folder)
            final = folder / 'final.exr'
            snapshot = scene(film, frame=7, camera={'matrix': rdla.IDENTITY, 'focal_mm': 35, 'film_mm': 24.0, 'f_stop': 9000, 'focus_distance': 1.5}, meshes=[{'name': 'tri', 'vertices': [[-1, -1, -3], [1, -1, -3], [0, 1, -3]],
                                                     'faces': [[0, 1, 2]], 'material': ''}])
            (folder / 'final.rdla').write_text(as_moonray(rdla.scene_text(snapshot, self.WIDTH, self.HEIGHT, 4, light, output_file=str(final))), encoding='utf-8')

            def run(args):
                done = subprocess.run([str(a) for a in args], env=env, capture_output=True, text=True, timeout=600,
                                      creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                self.assertEqual(done.returncode, 0, done.stdout[-600:] + done.stderr[-600:])
            run([runtime / 'moonray.exe', *native.arguments(folder / 'final.rdla', final, threads=4, mode='scalar')])
            inputs = rdla.filter_inputs_file(str(final))
            jobs, targets = denoised_filters.steps(runtime, snapshot, self.WIDTH, self.HEIGHT, final, inputs, folder, [key(film)], str(final), 'again')
            for tool, args, made in jobs:
                run([tool, *args])
            named = film['name']
            for name, path, chosen in (('moonray', final, ','.join('%s.%s' % (named, c) for c in 'RGB')), ('again', targets[key(film)], 'R,G,B'),
                                         ('beauty', final, 'R,G,B')):
                run([runtime / 'oiiotool.exe', path, '--ch', chosen, '-d', 'float', '-o', folder / (name + '.pfm')])
            moonray, again, beauty = ((folder / (name + '.pfm')).read_bytes() for name in ('moonray', 'again', 'beauty'))
            self.assertTrue(moonray == again, film['name'])
            self.assertTrue(moonray != beauty, film['name'])
            try:inputs.unlink()
            except OSError:pass
            shutil.rmtree(folder, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()

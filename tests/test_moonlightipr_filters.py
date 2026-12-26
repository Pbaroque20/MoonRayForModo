# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Display filters in MoonLightIPR (moonlightipr_filters, live_filters; the user, 2026-12-22: "make moonlightIPR support
the display filters"): which of its pictures stands for what a filter reads, what is said of a filter it cannot show, and
the filter program kept running (modo_display_filters.exe --serve), whose pictures are its one-off runs' own. The renderer
is checked in tools/check_moonlightipr_filters.py, with Modo's Python."""
import mmap
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tests'))
from moonray_modo import denoised_filters, entities, moonlightipr_aovs, moonlightipr_filters, options  # noqa: E402
from test_denoised_filters import DOF, FILM, GREY, ON_GREY, TOON, key, runtime_with_program, scene  # noqa: E402

SHADOW = {'identity': 'sh1', 'name': 'Shadows', 'class': 'ShadowDisplayFilter',
          'parameters': {'occluded': 'Direct diffuse', 'unoccluded': 'Diffuse without shadows (shadow pass)'}}


class Pictures(unittest.TestCase):
    def test_a_film_is_made_from_the_beauty(self):
        self.assertEqual(moonlightipr_filters.reads(scene(FILM), key(FILM)), ({'Beauty': ('beauty', '-')}, []))
        self.assertEqual(moonlightipr_filters.reads(scene(GREY, ON_GREY), key(ON_GREY)), ({'Beauty': ('beauty', '-')}, []))

    def test_a_number_is_one_channel_of_its_picture(self):
        made, missing = moonlightipr_filters.reads(scene(DOF), key(DOF))
        self.assertEqual((made, missing), ({'Beauty': ('beauty', '-'), 'Camera depth': ('depth', '@1')}, []))

    def test_normals_are_turned_to_the_camera(self):
        # A camera looking down by a tenth: the world's up is mostly its up, and a little towards it, as MoonRay has it.
        made, _ = moonlightipr_filters.reads(scene(TOON), key(TOON))
        picture, held = made['Shading normal']
        self.assertEqual((picture, held), ('normal', '@turn'))
        down = [2, 0, 0, 0, 0, .995, -.1, 0, 0, .1, .995, 0, 5, 6, 7, 1]
        said = moonlightipr_filters.channels(held, {'camera': {'matrix': down}})
        rows = [float(v) for v in said[len('@turn:'):].split()]
        self.assertEqual(len(rows), 9)
        for got, want in zip(rows, (1, 0, 0, 0, .99499, -.1, 0, .1, .99499)):
            self.assertAlmostEqual(got, want, 3)
        self.assertEqual(moonlightipr_filters.channels('@1', {}), '@1')

    def test_every_picture_named_is_one_it_makes(self):
        for held in list(moonlightipr_filters.SAME) + [picture for picture, _ in moonlightipr_filters.NEAR.values()]:
            self.assertIn(held, moonlightipr_aovs.AOVS)
        for held in list(moonlightipr_filters.SAME) + list(moonlightipr_filters.NEAR):
            self.assertIn(held, options.AOVS)

    def test_what_it_does_not_make_is_named(self):
        made, missing = moonlightipr_filters.reads(scene(SHADOW), key(SHADOW))
        self.assertEqual(missing, ['Diffuse without shadows (shadow pass)'])


class Notices(unittest.TestCase):
    def test_a_film_needs_none(self):
        self.assertEqual(moonlightipr_filters.notices(scene(FILM, DOF)), [])

    def test_toon_says_its_light_passes_are_whole(self):
        said, = moonlightipr_filters.notices(scene(TOON))
        self.assertIn('Toon from its Diffuse and Glossy, direct and indirect light together', said)

    def test_one_it_cannot_show_says_what_it_lacks(self):
        said, = moonlightipr_filters.notices(scene(SHADOW))
        self.assertIn('shows the beauty for Shadows', said)
        self.assertIn('Diffuse without shadows', said)

    def test_the_scene_handed_to_it_no_longer_says_it_shows_none(self):
        warnings = []
        entities.preview(scene(FILM, SHADOW, lights=[], environments=[], materials={}), warnings)
        self.assertFalse([w for w in warnings if 'does not show' in w], warnings)
        self.assertEqual(len([w for w in warnings if 'Shadows' in w]), 1)


class ChosenAfterwards(unittest.TestCase):
    def test_nothing_is_said_while_its_picture_is_made(self):
        """A display filter chosen once MoonLightIPR's render had ended: "Selected output will be available after a preview with
        these outputs completes." stood under the film itself, shown a moment later (2026-12-25). The behaviour needs PySide2."""
        kit = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
        cache = (kit / 'buffer_cache.py').read_text(encoding='utf-8')
        lacks = cache.index("if frame is None or (key not in frame['files'] and key not in frame.get('linear',{})):")
        self.assertLess(lacks, cache.index('if self.making(key):return'))
        self.assertLess(cache.index('if self.making(key):return'), cache.index("'Selected output will be available"))
        render = (kit / 'render.py').read_text(encoding='utf-8')
        self.assertIn('self.buffers.making=self._moonlightipr_making', render)
        # Not where it cannot be made: then the beauty is there under its name, and the notice says why.
        self.assertIn('self.using_moonlightipr and self.live_filters.key==key and not self.live_filters.refused', render)


@unittest.skipIf(runtime_with_program() is None, 'No runtime with modo_display_filters.exe and dwVintageFilter')
class KeptRunning(unittest.TestCase):
    def shared(self, data):
        self.named = getattr(self, 'named', 0) + 1
        name = 'MoonRayForModo_test_%d_%d' % (os.getpid(), self.named)
        memory = mmap.mmap(-1, len(data), tagname=name)
        self.addCleanup(memory.close)
        memory[:] = data
        return name, memory

    def test_its_pictures_are_a_run_of_its_own(self):
        from moonray_modo import native
        runtime = runtime_with_program()
        env = native.environment(runtime)
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        width, height = 61, 37
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            beauty, depth = folder / 'beauty.pfm', folder / 'depth.pfm'
            for path, scale in ((beauty, 7.0), (depth, 3.0)):
                path.write_bytes(b'PF\n%d %d\n-1.0\n' % (width, height) + b''.join(
                    struct.pack('<3f', *(((i * k * 37) % 101) / 101 * scale for k in (3, 5, 7))) for i in range(width * height)))
            blur = dict(DOF, parameters=dict(DOF['parameters'], use_camera_attributes=False, aperture=9000.0, focal_length=35.0, focus_distance=1.0))
            snapshot = scene(FILM, blur)
            # One scene for each run, as the preview has: the filter looked at.
            process = subprocess.Popen([str(denoised_filters.program(runtime)), '--serve'], env=env, stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, text=True, encoding='utf-8', creationflags=flags)

            def ask(*fields):
                process.stdin.write('\t'.join(map(str, fields)) + '\n')
                process.stdin.flush()
                while True:
                    line = process.stdout.readline()
                    self.assertTrue(line, 'the program ended')
                    if line.startswith(('@@MODO_FILTERS DONE', '@@MODO_FILTERS FAILED')):
                        return line.strip()
            try:
                self.assertTrue(ask('run', 1, '--output', 'x', folder / 'x.pfm').startswith('@@MODO_FILTERS FAILED 1 no scene'))
                for number, entity in enumerate((FILM, DOF), 2):
                    made, _ = moonlightipr_filters.reads(snapshot, key(entity))
                    text = folder / 'filters.rdla'
                    text.write_text(denoised_filters.scene_text(snapshot, width, height, [key(entity)]), encoding='utf-8')
                    fields = []
                    for name, (picture, channels) in sorted(made.items()):
                        fields += ['--input', entities.INPUT_PREFIX + name, {'beauty': beauty, 'depth': depth}[picture], channels]
                    output = ['--output', denoised_filters.OUTPUT_PREFIX + key(entity)]
                    self.assertEqual(ask('scene', text), '@@MODO_FILTERS DONE 0')
                    self.assertEqual(ask('run', number, *fields, *output, folder / 'kept.pfm'), '@@MODO_FILTERS DONE %d' % number)
                    alone = subprocess.run([str(denoised_filters.program(runtime)), str(text), *map(str, fields), *output, str(folder / 'alone.pfm')],
                                           env=env, capture_output=True, text=True, creationflags=flags)
                    self.assertEqual(alone.returncode, 0, alone.stderr)
                    kept = (folder / 'kept.pfm').read_bytes()
                    self.assertEqual(kept, (folder / 'alone.pfm').read_bytes())
                    self.assertNotEqual(kept[-width * height * 12:], beauty.read_bytes()[-width * height * 12:])
                    # By memory both programs see, as the preview gives and takes them (live_filters.Shared): the same bytes.
                    if b'memory:' in denoised_filters.program(runtime).read_bytes():
                        given = {path: self.shared(path.read_bytes()) for path in (beauty, depth)}
                        out = self.shared(bytes(len(kept)))
                        by_memory = ['memory:' + given[field][0] if field in given else field for field in fields]
                        self.assertEqual(ask('run', 7, *by_memory, *output, 'memory:' + out[0]), '@@MODO_FILTERS DONE 7')
                        self.assertEqual(out[1][:], kept)
                        small = self.shared(b'PF\n1 1\n')
                        self.assertIn('no room for the picture', ask('run', 7, *by_memory, *output, 'memory:' + small[0]))
                        self.assertIn('cannot open memory:', ask('run', 7, *by_memory, *output, 'memory:MoonRayForModo_there_is_none'))
                # Directions turned: the program's own product, against one made here, seen through a filter that changes nothing.
                see = {'identity': 'see', 'name': 'See', 'class': 'ColorCorrectDisplayFilter', 'parameters': {'input': 'Beauty'}}
                text.write_text(denoised_filters.scene_text(scene(see), width, height, [key(see)]), encoding='utf-8')
                rows = (0, 1, 0, .6, 0, .8, .8, 0, -.6)
                self.assertEqual(ask('scene', text), '@@MODO_FILTERS DONE 0')
                self.assertEqual(ask('run', 8, '--input', entities.INPUT_PREFIX + 'Beauty', beauty, '@turn:' + ' '.join(map(str, rows)),
                                     '--output', denoised_filters.OUTPUT_PREFIX + key(see), folder / 'turned.pfm'), '@@MODO_FILTERS DONE 8')
                given, got = (struct.unpack('<%df' % (width * height * 3), path.read_bytes()[-width * height * 12:]) for path in (beauty, folder / 'turned.pfm'))
                for i in range(0, width * height * 3, 3 * 97):
                    for r in range(3):
                        self.assertAlmostEqual(got[i + r], sum(given[i + c] * rows[r * 3 + c] for c in range(3)), 4)
                self.assertTrue(ask('run', 9, '--input', entities.INPUT_PREFIX + 'Beauty', folder / 'none.pfm', '-', *output, folder / 'x.pfm').startswith('@@MODO_FILTERS FAILED 9'))
            finally:
                process.stdin.close()
                self.assertEqual(process.wait(10), 0)
                process.stdout.close()


if __name__ == '__main__':
    unittest.main()

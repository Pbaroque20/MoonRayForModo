# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A drag's picture moved on with the camera while the next one is drawn (moved_picture): how deep a picture lies as the renderers write it
(native-port/picture_depths.h) and the kit reads it, the cameras between which it is moved, and who asks for it. The drawing itself is tried by
tools/check_moved_picture.py, which needs a graphics card's OpenGL."""
import ctypes
import math
import os
import random
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tests'))
from moonray_modo import moved_picture, shared_image  # noqa: E402
from test_edits_at_once import _function  # noqa: E402
from test_large_shared_frames import LargeFrames  # noqa: E402

COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
PACKAGE = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
WRITER = '''
#include <cstdio>
#include "picture_depths.h"
int main(int, char** a) {
    unsigned size[2];
    std::FILE* in = std::fopen(a[1], "rb");
    std::fread(size, 4, 2, in);
    std::vector<float> depth(size_t(size[0]) * size[1]);
    std::fread(depth.data(), 4, depth.size(), in), std::fclose(in);
    std::vector<char> out(PictureDepths::bytes(size[0], size[1]));
    PictureDepths::write(out.data(), size[0], size[1], [&](size_t i) { return depth[i]; }, [](size_t n, const auto& f) { for (size_t k = 0; k < n; ++k) f(k); });
    std::FILE* to = std::fopen(a[2], "wb");
    std::fwrite(out.data(), 1, out.size(), to), std::fclose(to);
}
'''


class Written(unittest.TestCase):
    @unittest.skipUnless(COMPILER.is_file(), 'the toolchain is not here')
    def test_the_nearest_of_nine_as_a_share_of_the_nearest(self):
        rng, width, height = random.Random(4), 37, 23
        depth = [rng.choice((0.0, rng.uniform(1.0, 50.0))) for _ in range(width * height)]
        with tempfile.TemporaryDirectory() as folder:
            given, made, source, program = (Path(folder, name) for name in ('given', 'made', 'write.cpp', 'write.exe'))
            given.write_bytes(struct.pack('<2I%df' % len(depth), width, height, *depth))
            source.write_text(WRITER, encoding='utf-8')
            path = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
            subprocess.run([str(COMPILER), '-std=c++17', '-O2', '-Wall', '-Wno-unused-result', '-I' + str(ROOT / 'native-port'), '-o', str(program), str(source)], check=True, env=path,
                           capture_output=True)
            subprocess.run([str(program), str(given), str(made)], check=True, env=path)
            data = made.read_bytes()
        across, down, nearest, none = shared_image.DEPTHS.unpack(data[:16])
        numbers = struct.unpack('<%dH' % (width * height), data[16:])
        inverse = [1.0 / struct.unpack('<f', struct.pack('<f', value))[0] if value > 0 else 0.0 for value in depth]
        known = sorted(value for value in inverse if value)
        self.assertEqual((across, down, none), (width, height, 0))
        self.assertAlmostEqual(nearest, known[len(known) - 1 - len(known) // 200], places=5)
        for y in range(height):
            for x in range(width):
                about = max(inverse[(height - 1 - v) * width + u] for v in range(max(0, y - 1), min(height, y + 2)) for u in range(max(0, x - 1), min(width, x + 2)))
                self.assertLessEqual(abs(numbers[y * width + x] - min(65535, about / nearest * 65535)), 1.0, (x, y))

    def test_the_card_does_the_same(self):
        kernel = (ROOT / 'moonlightipr/src/picture/picture.cu').read_text(encoding='utf-8')
        body = kernel[kernel.index('void pictureDepths('):]
        for said in ('for (unsigned y = py ? py - 1 : 0; y <= py + 1 && y < height; ++y)', '1.0f / least / nearest * 65535.0f + 0.5f', 'out[size_t(height - 1 - py) * width + px]'):
            self.assertIn(said, body[:body.index('\n}')])
        for said in ('PictureDepths::closest(looked)', 'PictureDepths::bytes(impl->params.width, impl->params.height)'):
            self.assertIn(said, (ROOT / 'moonlightipr/src/renderer.cpp').read_text(encoding='utf-8'))


@unittest.skipUnless(sys.platform == 'win32', 'Windows shared memory')
class Handed(LargeFrames):
    """As a renderer hands them over: after a drag's picture, or by themselves."""
    test_a_4k_picture_is_taken_whole = test_its_sides_are_still_those_of_a_render = test_one_ready_to_draw_goes_straight_to_where_it_is_drawn_from = None

    def handed(self, serial, key, width, height, body, room=None):
        api = ctypes.WinDLL('kernel32')
        api.CreateFileMappingW.restype = api.CreateEventW.restype = api.MapViewOfFile.restype = ctypes.c_void_p
        api.CreateFileMappingW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_wchar_p]
        api.MapViewOfFile.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_size_t]
        api.UnmapViewOfFile.argtypes = api.CloseHandle.argtypes = [ctypes.c_void_p]
        name = 'Local\\MoonRayForModo_%d_%d' % (os.getpid(), 700 + serial)
        ack = api.CreateEventW(None, True, False, name + '_ack')
        mapping = api.CreateFileMappingW(ctypes.c_void_p(-1), None, 4, 0, len(body), name)
        view = api.MapViewOfFile(mapping, 2, 0, 0, len(body))
        ctypes.memmove(view, body, len(body))
        api.UnmapViewOfFile(view)
        self.addCleanup(api.CloseHandle, mapping)
        self.addCleanup(api.CloseHandle, ack)
        return shared_image.receive('@@MODO_SHARED %d %s %d %d %s' % (serial, key, width, height, name), os.getpid(), room)

    def test_with_a_drags_picture(self):
        colours, numbers = bytes(range(256)) * 6, struct.pack('<96H', *range(96))
        held = {}

        class Room:
            def __call__(self, width, height):
                held['memory'] = ctypes.create_string_buffer(width * height * 4)
                return ctypes.addressof(held['memory']), SimpleNamespace()

            def depths(self, image, count):
                return (ctypes.c_uint16 * count)()
        body = colours + shared_image.DEPTHS.pack(12, 8, 0.5, 0) + numbers
        serial, key, width, height, image = self.handed(3, 'display8z_beauty', 24, 16, body, Room())
        self.assertEqual((serial, key, width, height, held['memory'].raw), (3, 'display8_beauty', 24, 16, colours))
        self.assertEqual((image.depths.width, image.depths.height, image.depths.nearest, list(image.depths.numbers)), (12, 8, 0.5, list(range(96))))
        # One that says what cannot be is a picture without them.
        for across, down, nearest in ((25, 8, 0.5), (0, 8, 0.5), (12, 17, 0.5), (12, 8, 0.0), (12, 8, float('nan')), (12, 8, float('inf'))):
            image = self.handed(4, 'display8z_beauty', 24, 16, colours + shared_image.DEPTHS.pack(across, down, nearest, 0) + numbers, Room())[4]
            self.assertIsNone(image.depths, (across, down, nearest))

    def test_by_themselves(self):
        serial, key, width, height, depths = self.handed(5, 'depths8z_beauty', 24, 16, shared_image.DEPTHS.pack(24, 16, 2.0, 0) + struct.pack('<384H', *range(384)))
        self.assertEqual((serial, key, width, height, depths.nearest, depths.numbers[383]), (5, 'depths', 24, 16, 2.0, 383))


class Cameras(unittest.TestCase):
    CAMERA = {'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 2, 3, 4, 1], 'focal_mm': 50.0, 'film_mm': 36.0, 'film_offset': [2.0, -1.0], 'pixel_aspect': 1.0}

    def test_a_place_in_the_picture_is_where_the_outline_has_it(self):
        from moonray_modo.selection_outline import projector
        for camera in (self.CAMERA, dict(self.CAMERA, pixel_aspect=1.2, film_offset=[0.0, 3.0])):
            place, axes, lay, before = moved_picture.seen(camera, 640, 360)
            self.assertEqual(before, 0.0)
            project = projector(dict(camera, projection='persp'), 640, 360)
            for point in ((2.3, 3.1, -6.0), (0.5, 3.5, 0.0), (3.0, 2.0, -1.0)):
                own = [sum((p - o) * a for p, o, a in zip(point, place, axis)) for axis in axes]
                slope = own[0] / -own[2], own[1] / -own[2]
                u, v = (slope[0] - lay[2]) / lay[0], (slope[1] - lay[3]) / lay[1]
                x, y = project(point)[:2]
                self.assertAlmostEqual(u, x, places=6)
                self.assertAlmostEqual(v, y, places=6)

    def test_from_one_to_another(self):
        turn = 0.2
        other = dict(self.CAMERA, matrix=[math.cos(turn), 0, -math.sin(turn), 0, 0, 1, 0, 0, math.sin(turn), 0, math.cos(turn), 0, 2.5, 3, 4, 1])
        then, now = (moved_picture.seen(camera, 640, 360) for camera in (self.CAMERA, other))
        columns, shift = moved_picture.between(then, now)
        self.assertEqual([round(value, 9) for value in shift], [0.5, 0.0, 0.0])
        # A direction of the one, by the axes of the other: its own axis across, for one.
        self.assertEqual([round(value, 9) for value in columns[:3]], [round(math.cos(turn), 9), 0.0, round(-math.sin(turn), 9)])
        self.assertEqual(moved_picture.between(then, then), ([1, 0, 0, 0, 1, 0, 0, 0, 1], [0, 0, 0]))

    def test_through_a_vintage_lens_as_from_where_its_glass_stands(self):
        from moonray_modo import focus
        plain = {'camera': self.CAMERA, 'entities': [{'class': 'PerspectiveCamera', 'parameters': {}}]}
        self.assertIs(moved_picture.lens(plain), self.CAMERA)
        self.assertEqual(moved_picture.lens(plain, [2] * 16)['matrix'], [2] * 16)
        self.assertEqual((self.CAMERA['matrix'][12], moved_picture.lens({})), (2, None))
        seen = []
        with mock.patch.object(focus, 'through_glass', lambda scene: seen.append(scene) or {'camera': dict(scene['camera'], focal_mm=58.0, film_behind=0.06)}):
            for scene in ({'camera': dict(self.CAMERA, vintage={'a lens': 1}), 'entities': []}, {'camera': self.CAMERA, 'entities': [{'class': 'VintageCamera', 'parameters': {}}]}):
                camera = moved_picture.lens(scene, self.CAMERA['matrix'])
                self.assertEqual((camera['focal_mm'], moved_picture.seen(camera, 640, 360)[3]), (58.0, 0.06))
        self.assertEqual(len(seen), 2)

    def test_cameras_whose_pictures_are_not_moved(self):
        for camera in (None, {}, dict(self.CAMERA, projection='ortho'), dict(self.CAMERA, projection='spherical'), dict(self.CAMERA, stereo={'eye': 'left'}), dict(self.CAMERA, focal_mm=0),
                       dict(self.CAMERA, matrix=[0] * 16), dict(self.CAMERA, matrix=[1, 0, 0]), dict(self.CAMERA, matrix=[float('nan')] * 16)):
            self.assertIsNone(moved_picture.seen(camera, 640, 360), camera)


class Asked(unittest.TestCase):
    def test_the_renderers_are_asked_and_the_window_moves(self):
        said = {name: (PACKAGE / name).read_text(encoding='utf-8') for name in ('moonlightipr_session.py', 'native.py', 'panel.py', 'preferences.py', 'viewer.py')}
        # Asked for where it is switched on alone, and off unless it is (the user, 2026-12-31: "you lose some of the object for milliseconds").
        self.assertIn("env.insert('MOONLIGHTIPR_DRAG_DEPTHS', '1' if self.moved else '0')", said['moonlightipr_session.py'])
        self.assertIn("'XPU2_SESSION_DRAG_DEPTHS': '1' if moved_pictures() else '0',", said['native.py'])
        self.assertIn("'drags/moved': (False, bool),", said['preferences.py'])
        self.assertIn("if not self.preview.readied and self.preferences.get('drags/moved') and (", said['panel.py'])
        # As the registry gives a switch back: a word, "false" no less than "true". (Taken for yes, once switched on it was never off again.)
        from moonray_modo import native
        for stored, on in (('false', False), ('true', True), (False, False), (True, True), (None, False)):
            with mock.patch.object(native, '_setting', lambda key, default, stored=stored: default if stored is None else stored):
                self.assertIs(native.moved_pictures(), on, stored)
        # A renderer started without it starts again where it is switched on, and the other way round.
        self.assertIn('or native.moved_pictures() != self.moved):', said['moonlightipr_session.py'])
        persistent = (PACKAGE / 'persistent.py').read_text(encoding='utf-8')
        self.assertEqual(persistent.count('+native.source_switches()+(started_as(self),)'), 2)
        started = _function('persistent.py', 'started_as', native=SimpleNamespace(moved_pictures=lambda: self.on), xpu2_chosen=lambda session: session)
        for self.on, chosen, name in ((False, True, True), (True, True, 'moved'), (False, False, False), (True, False, False)):
            self.assertEqual(started(chosen), name)     # (MoonRay's own knows nothing of it, and goes on.)
        self.assertIn("if carried and not (getattr(self,'_nav',None) or {}).get('moved'):", said['panel.py'])
        self.assertIn("if not matrix or not getattr(self,'_kept_capture',None) or not getattr(self,'_following',False) or not self.preferences.get('drags/moved'):return False",
                      said['panel.py'])
        self.assertIn('elif not self._draw_moved(painter):', said['viewer.py'])
        # Each asks in its own words, and hands over what the kit reads.
        self.assertIn('getenv("MOONLIGHTIPR_DRAG_DEPTHS")', (ROOT / 'moonlightipr/session/moonlightipr_session.cpp').read_text(encoding='utf-8'))
        session = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
        self.assertIn('getenv("XPU2_SESSION_DRAG_DEPTHS")', session)
        self.assertIn('displayTable, sharedMutex, rheaView.drawnDepths(), colours ? 3 : 4,', session)

    def test_the_picture_at_rest_that_a_drag_begins_from(self):
        text = (PACKAGE / 'render.py').read_text(encoding='utf-8')
        start = text.index('    def picture_lies(self):')
        space = {}
        exec(__import__('textwrap').dedent(text[start:text.index('\n    def ', start + 10)]), space)
        depths, camera = object(), {'matrix': 1}

        def renderer(**more):
            held = dict(closed=False, film_key='', using_moonlightipr=True, using_session=False, moonlightipr=SimpleNamespace(resting=(7, depths)), session=SimpleNamespace(resting=(3, depths)),
                        step_cameras={7: camera, 3: camera}, moonlightipr_newest=7, shown_serial=3)
            held.update(more)
            return SimpleNamespace(**held)
        lies = space['picture_lies']
        self.assertEqual(lies(renderer()), (depths, camera))
        self.assertEqual(lies(renderer(using_moonlightipr=False, using_session=True)), (depths, camera))
        for more in (dict(closed=True), dict(film_key='a film'), dict(moonlightipr_newest=8), dict(moonlightipr=SimpleNamespace(resting=None)), dict(moonlightipr=SimpleNamespace(resting=(7, None))),
                     dict(step_cameras={}), dict(using_moonlightipr=False), dict(using_moonlightipr=False, using_session=True, shown_serial=4)):
            self.assertIsNone(lies(renderer(**more)), more)


class Ahead(unittest.TestCase):
    """Where a camera that is dragged will be when the next picture is on screen."""

    @staticmethod
    def turned(angle, place=(0.0, 0.0, 0.0), size=1.0):
        s, c = math.sin(angle), math.cos(angle)
        return [c * size, 0.0, -s * size, 0.0, 0.0, size, 0.0, 0.0, s * size, 0.0, c * size, 0.0] + list(place) + [1.0]

    def test_a_steady_way_goes_on(self):
        way = []
        for step in range(4):
            moved_picture.went(way, self.turned(0.02 * step, (0.1 * step, 0.0, 1.0), 2.0), now=5.0 + 0.03 * step)
        # (Three steps of 30 ms further on: the same turn and the same way again for each, as large as it is.)
        for got, wanted in zip(moved_picture.ahead(way, 0.09, now=5.09), self.turned(0.02 * 6, (0.6, 0.0, 1.0), 2.0)):
            self.assertAlmostEqual(got, wanted, 9)
        # Asked for a while after it was last seen to move, as Modo was busy: that while is of its way too.
        for got, wanted in zip(moved_picture.ahead(way, 0.09, now=5.12), self.turned(0.02 * 7, (0.7, 0.0, 1.0), 2.0)):
            self.assertAlmostEqual(got, wanted, 9)

    def test_nothing_to_go_by(self):
        way = []
        self.assertIsNone(moved_picture.ahead(way, 0.1, now=1.0))
        for angle, at, lead, known in ((0.0, 1.0, 0.1, False),       # its first place
                                       (0.1, 1.01, 0.1, False),      # two moves right after each other
                                       (0.2, 1.04, 0.0, False),      # how long a picture takes is not known
                                       (0.3, 1.05, 0.1, True)):
            moved_picture.went(way, self.turned(angle), now=at)
            self.assertEqual(moved_picture.ahead(way, lead, now=at) is not None, known, at)

    def test_a_hand_that_rests(self):
        way = []
        for step in range(4):
            moved_picture.went(way, self.turned(0.02 * step), now=5.0 + 0.03 * step)
        moved_picture.went(way, self.turned(0.06), now=5.12)                    # (looked at again: it did not move)
        self.assertEqual((len(way), moved_picture.rests(way, now=5.12), moved_picture.rests(way, now=5.16)), (4, False, True))
        self.assertIsNone(moved_picture.ahead(way, 0.09, now=5.16))
        # And one that goes on after a rest is not led by the way before it.
        moved_picture.went(way, self.turned(0.08), now=5.30)
        self.assertIsNone(moved_picture.ahead(way, 0.09, now=5.30))

    def test_how_long_a_picture_takes(self):
        clock, renderer = [10.0], SimpleNamespace()
        with mock.patch.object(moved_picture.time, 'perf_counter', lambda: clock[0]):
            self.assertEqual(moved_picture.lead(renderer), moved_picture.AHEAD_FIRST)
            for serial in range(1, 30):
                moved_picture.noted(renderer, serial, {'camera': {'matrix': [serial]}})
                clock[0] += 0.05
                picture = SimpleNamespace(depths=object())
                moved_picture.told(renderer, picture, serial)
                self.assertEqual(picture.camera, {'matrix': [serial]})
            self.assertAlmostEqual(moved_picture.lead(renderer), 0.075, 6)          # there after 50 ms, and on screen for 50
            self.assertEqual((len(renderer.step_cameras), sorted(renderer.step_times)), (16, sorted(renderer.step_cameras)))
            # (A pause between two drags says nothing of how fast they come.)
            clock[0] += 9.0
            moved_picture.told(renderer, SimpleNamespace(depths=object()), 29)
            self.assertAlmostEqual(moved_picture.lead(renderer), 0.075, 6)
            renderer.step_takes = [3.0]
            self.assertEqual(moved_picture.lead(renderer), moved_picture.AHEAD_MOST)

    def test_the_renderer_alone_is_led(self):
        led = _function('panel.py', '_led')
        moved = []

        def panel(**more):
            said = dict(_nav=None, _camera_place=self.turned(0.0), preview=SimpleNamespace(moving=(1, 2), drawing=object()), renderer=object(),
                        preferences={'drags/moved': True}, _drag_count=moved.append, _carry_camera=lambda scene, carried, place: dict(scene, camera=place))
            said.update(more)
            return SimpleNamespace(**said)
        scene, places = {'camera': 'where it is'}, []
        with mock.patch.object(moved_picture, 'lead', lambda renderer: 0.1), mock.patch.object(moved_picture, 'ahead', lambda way, lead: places.append(way[-1][1]) or ['ahead']):
            one = panel()
            self.assertEqual(led(one, scene, {'camera'}), {'camera': ['ahead']})
            self.assertEqual((one._led_from, scene, moved), ({'camera'}, {'camera': 'where it is'}, ['led ahead']))
            # Pulled in the preview itself, from where the hand is, which Modo's camera follows a step behind.
            led(panel(_nav={'moved': True, 'matrix': self.turned(0.4)}), scene, {'camera'})
            self.assertEqual(places[-1], self.turned(0.4))
            for other in (dict(preview=SimpleNamespace(moving=None, drawing=object())), dict(preview=SimpleNamespace(moving=(1, 2), drawing=False)),
                          dict(preferences={'drags/moved': False}), dict(_camera_place=None)):
                one = panel(**other)
                self.assertIs(led(one, scene, {'camera'}), scene)
                self.assertIsNone(one._led_from)
            self.assertIs(led(panel(), scene, set()), scene)
        with mock.patch.object(moved_picture, 'lead', lambda renderer: 0.0):
            one = panel()
            self.assertIs(led(one, scene, {'camera'}), scene)
            self.assertIsNone(one._led_from)

    def test_all_else_goes_by_where_it_is(self):
        """The scene kept (the outlines over the picture, the next step, the release) has the camera where it is."""
        step_on = _function('panel.py', '_step_on', DRAG_MARKS=('_drag', '_xpu2_drag', '_camera_delta'))
        handed = []
        panel = SimpleNamespace(_step_before={'camera': 'before'}, renderer=SimpleNamespace(step=lambda scene, before: handed.append(scene) or True),
                                refine_timer=SimpleNamespace(stop=lambda: None), detail_timer=SimpleNamespace(start=lambda: None), _set_rendering=lambda on: None)
        exact, meshes = {'camera': {'matrix': 'here'}}, object()
        exact['meshes'] = meshes
        step = dict(exact, camera={'matrix': 'ahead'}, _drag=True)
        self.assertTrue(step_on(panel, step, exact))
        self.assertIs(handed[0], step)
        self.assertEqual(panel._kept_capture, exact)
        self.assertEqual(panel._ipr_refine_scene, dict(exact, _drag=True))
        self.assertIs(panel._step_before, step)
        body = (PACKAGE / 'panel.py').read_text(encoding='utf-8')
        tick = body[body.index('    def _live_tick(self):'):body.index('    def stop(self):')]
        self.assertEqual(tick.count('scene if rests else self._led(scene,carried)'), 2)
        self.assertEqual(tick.count("if self._led_from:self._led_from=None;step="), 2)     # (a step that cannot be gone on to is of where it is)
        self.assertIn('if rests:polled=set(self._led_from);self._led_from=None;', tick)                  # (once: it rests on)


if __name__ == '__main__':
    unittest.main()

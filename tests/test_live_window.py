# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A drag's pictures in a window of their own over the preview's (live_window.py, native-modo/live_window.cpp, native-port/modo_live_picture.h)."""
import ctypes
import importlib.util
import mmap
import os
import struct
import sys
import time
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
ADAPTER = ROOT / 'kit/MoonRayForModo/bin/MoonRayGeometry.lx'


class Picture:
    """What of a QImage is asked for here."""
    Format_RGBX8888 = 'rgbx'

    def __init__(self, width, height, form=None):
        self.held, self.size = bytearray(width * height * 4), (width, height)

    def isNull(self): return False
    def bytesPerLine(self): return self.size[0] * 4
    def width(self): return self.size[0]
    def height(self): return self.size[1]
    def bits(self): return self.held


class Plugin:
    """The plug-in's calls: what it was told, and what it has shown."""

    def __init__(self):
        self.calls, self.shown, self.kept, self.works, self.inside = [], 0, None, 1, 1

    def MR_live_place(self, handle, place, under, around, on):
        self.calls.append(('place', [round(v, 2) for v in place], under, on))
        return self.works

    def MR_live_within(self, handle, place, holder, around, on):
        self.calls.append(('within', [round(v, 2) for v in place], holder, on))
        return self.works and self.inside

    def MR_live_shown(self, handle): return self.shown
    def MR_live_enough(self, handle): self.calls.append(('enough',))
    def MR_live_over(self, handle, bits, width, height, stride): self.calls.append(('over', bits is not None, width, height, stride))

    def MR_live_last(self, handle, to, most, width, height):
        if self.kept is None:
            return 0
        number, size, value = self.kept
        width.value, height.value = size
        if to:
            assert most == size[0] * size[1] * 4
            ctypes.memset(to, value, most)
        return number


class View:
    def __init__(self):
        self.alone, self.over, self.said, self.image, self.frame = True, None, [], 'before', (0, 20, 640, 360)

    def isVisible(self): return True
    def picture_alone(self): return self.alone
    def visibleRegion(self): return types.SimpleNamespace(boundingRect=self.rect)
    def rect(self): return (0, 0, 640, 400)
    def image_rect(self): return types.SimpleNamespace(**{name: (lambda v: lambda: v)(v) for name, v in zip(('x', 'y', 'width', 'height'), self.frame)})
    def devicePixelRatioF(self): return 1.5
    def over_picture(self): return self.over
    def set_image(self, image): self.image = image; self.said.append('image %d' % image.held[0])
    def repaint(self): self.said.append('painted')


class TheKitsSide(unittest.TestCase):
    def setUp(self):
        self.later = []
        core = types.ModuleType('PySide2.QtCore')
        core.QTimer = types.SimpleNamespace(singleShot=lambda ms, do: self.later.append((ms, do)))
        gui = types.ModuleType('PySide2.QtGui')
        gui.QImage = Picture
        qt = types.ModuleType('PySide2')
        qt.QtCore, qt.QtGui = core, gui
        spec = importlib.util.spec_from_file_location('live_window_alone', KIT / 'live_window.py')
        self.module = importlib.util.module_from_spec(spec)
        with mock.patch.dict(sys.modules, {'PySide2': qt, 'PySide2.QtCore': core, 'PySide2.QtGui': gui}):
            spec.loader.exec_module(self.module)
        self.plugin, self.view = Plugin(), View()
        self.module._LIVE.update(handle=1)
        self.module._library = lambda: self.plugin
        self.module._screen_place = lambda view: ((100, 200, 960, 600), 77)
        self.holder = 55
        self.module._place_within = lambda view: ((40, 60, 960, 600), self.holder)
        self.live = self.module.Live(self.view)

    def shows(self, number, value, size=(8, 4)):
        self.plugin.shown, self.plugin.kept = number, (number, size, value)

    def test_a_drag(self):
        self.live.begin()
        self.assertEqual(self.plugin.calls, [('place', [100, 200, 960, 600, 0, 30, 960, 540], 77, 1)])        # (in the screen's own pixels)
        self.live.begin()
        self.live.begin()
        self.assertEqual(len(self.plugin.calls), 1)     # (a look finds it where it was)
        self.assertFalse(self.live.shows())             # nothing of the drag has come: the preview paints on
        self.shows(3, 7)
        self.assertTrue(self.live.shows())
        self.view.frame = (10, 20, 640, 360)            # the picture moved in the preview
        self.live.begin()
        self.assertEqual(self.plugin.calls[-1], ('place', [100, 200, 960, 600, 15, 30, 960, 540], 77, 1))
        self.live.end()
        # The preview goes on from the last picture, painted before that window goes.
        self.assertEqual(self.plugin.calls[-1], ('enough',))
        self.assertEqual(self.view.said, ['image 7', 'painted'])
        self.assertFalse(self.live.shows())
        (wait, off), = self.later
        self.assertGreaterEqual(wait, 34)               # two turns of a screen of 60 a second
        off()
        self.assertEqual(self.plugin.calls[-1][0::3], ('place', 0))
        self.assertEqual(self.view.said, ['image 7', 'painted'])

    def test_a_part_of_modos_window(self):
        """What records Modo's window has the drag's pictures too: its own window is made in that one while nobody pulls, and a drag finds it there."""
        self.live.ready()
        self.live.ready()
        self.assertEqual(self.plugin.calls, [('within', [40, 60, 960, 600, 0, 0, 0, 0], 55, 0)])        # (once, unseen)
        self.live.begin()
        self.assertEqual(self.plugin.calls[-1], ('within', [40, 60, 960, 600, 0, 30, 960, 540], 55, 1))  # (from that window's corner)
        self.live.ready()                               # (never in the middle of one)
        self.shows(3, 7)
        self.live.end()
        self.live.ready()
        self.later[0][1]()
        self.assertEqual(self.plugin.calls[-1][0::3], ('within', 0))
        self.assertEqual(len(self.plugin.calls), 4)
        # The preview in another window of Modo's since: a drag begun before it is made there has its pictures above, the next one within.
        self.holder, self.plugin.shown = 56, 0
        self.live.begin()
        self.live.end()
        self.live.ready()
        self.live.begin()
        self.assertEqual([call[0::2] for call in self.plugin.calls[4:] if call[0] != 'enough'], [('place', 77), ('place', 77), ('within', 56), ('within', 56)])

    def test_where_it_cannot_be_a_part_of_it(self):
        self.plugin.inside = 0                          # (a window that would paint over it)
        self.live.ready()
        self.live.ready()
        self.live.begin()
        self.assertEqual([call[0] for call in self.plugin.calls], ['within', 'place'])
        for given in ('an older plug-in', 'asked for'):
            live, self.plugin = self.module.Live(self.view), Plugin()
            with mock.patch.dict(os.environ, {'MOONRAY_MODO_LIVE_WINDOW': 'above'} if given == 'asked for' else {}):
                if given != 'asked for':
                    self.plugin = types.SimpleNamespace(calls=self.plugin.calls, MR_live_place=self.plugin.MR_live_place, MR_live_shown=self.plugin.MR_live_shown)
                live.ready()
                live.begin()
            self.assertEqual([call[0] for call in self.plugin.calls], ['place'], given)

    def test_beside_the_usual_way(self):
        """Something new in the scene: the renderer's pictures come to the preview as ever, and there as well (2) while Modo draws its own views."""
        self.live.begin(beside=True)
        self.live.begin(beside=True)
        self.assertEqual([call[-1] for call in self.plugin.calls], [2])
        # A drag begun meanwhile has the window to itself.
        self.live.begin()
        self.assertEqual([call[-1] for call in self.plugin.calls], [2, 1])
        self.shows(2, 5)
        self.live.end()
        self.later[0][1]()
        self.assertEqual((self.view.said, self.plugin.calls[-1][-1]), (['image 5', 'painted'], 0))

    def test_a_picture_on_its_way_as_the_mouse_was_let_go(self):
        self.live.begin()
        self.shows(3, 7)
        self.live.end()
        self.shows(4, 9)
        self.later[0][1]()
        self.assertEqual(self.view.said, ['image 7', 'painted', 'image 9', 'painted'])

    def test_not_over_a_newer_one(self):
        self.live.begin()
        self.shows(3, 7)
        self.live.end()
        self.view.image = 'the picture at rest'
        self.shows(4, 9)
        self.later[0][1]()
        self.assertEqual(self.view.said, ['image 7', 'painted'])
        self.live.begin()
        self.shows(5, 9)
        self.live.end(newer=True)                       # one that came the usual way, on the preview already
        self.assertEqual(self.view.said, ['image 7', 'painted', 'painted'])

    def test_a_second_drag_at_once(self):
        self.live.begin()
        self.shows(3, 7)
        self.live.end()
        self.live.begin()
        count = len(self.plugin.calls)
        self.later[0][1]()                              # the first one's end comes round: the window is the second's now
        self.assertEqual(len(self.plugin.calls), count)
        self.assertEqual(self.plugin.calls[-1][0::3], ('place', 1))

    def test_what_the_preview_alone_can_draw(self):
        self.view.alone = False                         # two pictures compared, one channel, a gamma
        self.live.begin()
        self.assertEqual(self.plugin.calls, [])
        self.view.alone = True
        self.live.begin()
        self.view.alone = False
        self.live.begin()                               # chosen in the middle of a drag
        self.assertFalse(self.live.on)
        self.assertEqual(self.plugin.calls[-1][0::3], ('place', 0))

    def test_a_click(self):
        self.live.begin()
        self.live.end()
        self.assertEqual((self.view.said, self.later), ([], []))
        self.assertEqual(self.plugin.calls[-1][0::3], ('place', 0))

    def test_what_lies_over_the_picture(self):
        self.view.over = Picture(960, 600)
        self.live.begin()
        self.assertEqual(self.plugin.calls[-1], ('over', True, 960, 600, 3840))
        self.view.over = None
        self.live.cover()
        self.live.cover()
        self.assertEqual(self.plugin.calls[-1], ('over', False, 0, 0, 0))
        self.assertEqual([call[0] for call in self.plugin.calls].count('over'), 2)

    def test_where_it_cannot_draw(self):
        self.plugin.works = 0
        self.live.begin()
        self.assertFalse(self.live.on)
        self.module._LIVE.update(handle=None)           # an older plug-in, or switched off
        self.live.begin()
        self.live.end()
        self.assertFalse(self.live.shows())
        self.assertEqual(self.view.said, [])


class ToldOf(unittest.TestCase):
    def test_the_line(self):
        spec = importlib.util.spec_from_file_location('shared_image_alone', KIT / 'shared_image.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(module.shown('@@MODO_LIVE 12 display8_beauty 1920 1080'), (12, 'display8_beauty', 1920, 1080, None))
        for wrong in ('@@MODO_LIVE 12 display8_beauty 1920', '@@MODO_SHARED 1 a 2 3', '@@MODO_LIVE x a 2 3'):
            self.assertRaises(ValueError, module.shown, wrong)

    def test_both_ends_have_one_layout(self):
        """The head as the native test below writes it is modo_live_picture.h's."""
        header = (ROOT / 'native-port/modo_live_picture.h').read_text(encoding='utf-8')
        at = header.index('struct ModoLiveHead {')
        fields = [line.split('//')[0].strip() for line in header[at:header.index('static std::string pictures', at)].splitlines()[1:]]
        self.assertEqual([f for f in fields if f], ['static constexpr uint32_t Magic = 0x314c524du;', 'static constexpr LONG Slots = 3;', 'uint32_t magic;', 'volatile LONG wanted;',
                                                    'volatile LONG newest;', 'volatile LONG reading;', 'volatile LONG writer, serial;', 'volatile LONG64 room;', 'struct {',
                                                    'volatile LONG width, height;', 'volatile LONG64 number;', '} slot[Slots];'])


class ThePanel(unittest.TestCase):
    """When the window is put up beside the preview's own pictures, and when it goes (panel._shown_beside, _drag_live, _image)."""

    def setUp(self):
        self.source, self.now = (KIT / 'panel.py').read_text(encoding='utf-8'), 100.0
        self.said = []
        live = types.SimpleNamespace(on=False, shown=False, shows=lambda: live.on and live.shown)
        live.begin = lambda beside=False: self.said.append('beside' if beside else 'a drag') or setattr(live, 'on', True)
        live.end = lambda newer=False: self.said.append('end, a newer one there' if newer else 'end') or setattr(live, 'on', False)
        self.live = live
        self.panel = types.SimpleNamespace(preview=types.SimpleNamespace(live=live), _held=False, draft=types.SimpleNamespace(isChecked=lambda: False))
        self.panel._image_shown = lambda path: self.said.append(path)
        self.panel._dragged_now = lambda: False

    def call(self, name, *arguments):
        import textwrap
        at = self.source.index('    def %s(' % name)
        body = textwrap.dedent(self.source[at:self.source.index('\n    def ', at + 9)])
        clock = types.SimpleNamespace(monotonic=lambda: self.now)
        held = {'BESIDE_MOST': float(self.source.split('BESIDE_MOST=')[1].split('\n')[0]), '__name__': 'moonray_modo.panel', '__package__': 'moonray_modo'}
        timing = types.SimpleNamespace(now=lambda: 0.0, add=lambda *a: None)
        package = types.ModuleType('moonray_modo')
        package.drag_timing = timing
        with mock.patch.dict(sys.modules, {'time': clock, 'moonray_modo': package, 'moonray_modo.drag_timing': timing}):
            exec(body, held)
            return held[name](self.panel, *arguments)

    def test_it_stands_until_the_preview_has_a_picture_of_its_own(self):
        self.call('_shown_beside')
        self.call('_drag_live', False)                  # (the looks at rest that come after)
        self.call('_image', 'one of the scene before')  # nothing seen in it yet: it stands
        self.assertEqual(self.said, ['beside', 'one of the scene before'])
        self.live.shown = True
        self.call('_drag_live', False)
        self.call('_image', 'the new one')              # which waited for Modo's thread: the window may have a newer
        self.assertEqual(self.said[2:], ['the new one', 'end'])
        self.assertIsNone(self.panel._beside_since)
        # A drag's window is not kept so, and what comes past it is newer.
        self.call('_drag_live', True)
        self.call('_image', 'past it')
        self.assertEqual(self.said[4:], ['a drag', 'past it', 'end, a newer one there'])

    def test_not_for_ever(self):
        self.call('_shown_beside')
        self.now += 3.0
        self.call('_drag_live', False)
        self.assertEqual(self.said, ['beside'])
        self.now += 4.0
        self.call('_drag_live', False)
        self.assertEqual(self.said, ['beside', 'end'])

    def test_a_drag_takes_it_over(self):
        self.call('_shown_beside')
        self.call('_drag_live', True)
        self.call('_drag_live', False)
        self.assertEqual(self.said, ['beside', 'a drag', 'end'])
        self.live.on = True
        self.call('_shown_beside')                      # (a drag's: left alone)
        self.assertEqual(len(self.said), 3)


COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
RENDERER = r"""
#include <cstring>
#include <iostream>
#include "modo_shared_image.h"
int main() {
    const std::string name = "Local\\MoonRayLiveWay_" + std::to_string(GetCurrentProcessId());
    HANDLE m = CreateFileMappingA(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, sizeof(ModoLiveHead), name.c_str()), e = CreateEventA(nullptr, FALSE, FALSE, (name + "_fresh").c_str());
    auto* head = static_cast<ModoLiveHead*>(MapViewOfFile(m, FILE_MAP_ALL_ACCESS, 0, 0, sizeof(ModoLiveHead)));
    std::memset(head, 0, sizeof *head), head->newest = head->reading = -1, head->magic = ModoLiveHead::Magic;
    _putenv_s("MOONRAY_MODO_LIVE", name.c_str());
    ModoSharedImage image;
    const auto fill = [](void* to) { std::memset(to, 7, 4 * 3 * 4); };
    const auto now = [&](const char* what) { std::cout << what << " ready " << image.ready() << " instead " << ModoLivePicture::own().instead() << " beside " << ModoLivePicture::own().beside() << std::endl; };
    now("none"), image.publishBytes("1", "display8_beauty", 4, 3, 4, fill), now("none, one not taken");
    head->wanted = 1, now("a drag"), image.publishBytes("2", "display8_beauty", 4, 3, 4, fill);
    head->wanted = 2, now("beside"), std::cout << "handed over " << image.publishBytes("3", "display8_beauty", 4, 3, 4, fill) << std::endl;
    std::cout << "there " << (ModoLivePicture::own().write(4, 3, fill) != nullptr) << " " << head->slot[head->newest].number << std::endl;
}
"""


@unittest.skipUnless(sys.platform == 'win32' and COMPILER.is_file(), 'Requires the toolchain')
class TheRenderersSide(unittest.TestCase):
    def test_in_place_of_the_usual_way_and_beside_it(self):
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'way.cc', Path(folder) / 'way.exe'
            source.write_text(RENDERER, encoding='utf-8', newline='\n')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ['PATH'])
            made = subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-I' + str(ROOT / 'native-port'), str(source), '-o', str(program)], env=env, capture_output=True, text=True)
            self.assertEqual(made.returncode, 0, made.stderr[-3000:])
            ran = subprocess.run([str(program)], env=env, capture_output=True, text=True, timeout=60)
        said = [line.strip() for line in ran.stdout.splitlines() if line.strip()]
        told = [' '.join(line.split()[:5]) if line.startswith('@@') else line for line in said]
        self.assertEqual(told, ['none ready 1 instead 0 beside 0', '@@MODO_SHARED 1 display8_beauty 4 3', 'none, one not taken ready 0 instead 0 beside 0',
                                'a drag ready 1 instead 1 beside 0', '@@MODO_LIVE 2 display8_beauty 4 3',        # (told of, and no more)
                                # Beside: the usual way is as it was, its last picture not taken yet; and the window has room.
                                'beside ready 0 instead 0 beside 1', 'handed over 0', 'there 1 2'])


@unittest.skipUnless(sys.platform == 'win32' and ADAPTER.is_file(), 'the geometry adapter is not built (tools/build_modo_bridge.py)')
class TheWindow(unittest.TestCase):
    """The plug-in's own window, off the screen, with pictures written to it as a renderer writes them."""
    HEAD, SLOT = '<I i i i i i q', '<i i q'

    def setUp(self):
        library = ctypes.CDLL(str(ADAPTER))
        if not hasattr(library, 'MR_live_open'):
            self.skipTest('geometry adapter with MR_live_open not built (tools/build_modo_bridge.py)')
        library.MR_live_open.restype, library.MR_live_open.argtypes = ctypes.c_void_p, [ctypes.c_char_p]
        library.MR_live_place.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_double), ctypes.c_void_p, ctypes.c_uint, ctypes.c_int]
        library.MR_live_shown.restype, library.MR_live_shown.argtypes = ctypes.c_longlong, [ctypes.c_void_p]
        library.MR_live_last.restype = ctypes.c_longlong
        library.MR_live_last.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulonglong, ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint)]
        library.MR_live_close.argtypes = [ctypes.c_void_p]
        self.library, self.called = library, 'Local\\MoonRayLiveTest_%d_%d' % (os.getpid(), id(self))
        self.live = library.MR_live_open(self.called.encode())
        self.addCleanup(library.MR_live_close, self.live)
        self.head = mmap.mmap(-1, struct.calcsize(self.HEAD) + 3 * struct.calcsize(self.SLOT), tagname=self.called)
        api = ctypes.WinDLL('kernel32')
        api.OpenEventW.restype, api.SetEvent.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
        self.api, self.fresh = api, api.OpenEventW(2, False, self.called + '_fresh')
        self.number = 0

    def write(self, width, height, value, slot):
        """A picture as modo_live_picture.h writes one, in that slot of this process's first mapping."""
        room = (width * height * 4 + 0xffff) // 0x10000 * 0x10000
        self.pictures = getattr(self, 'pictures', None) or mmap.mmap(-1, room * 3, tagname='%s_%d_1' % (self.called, os.getpid()))
        self.pictures[room * slot:room * slot + width * height * 4] = bytes([value]) * (width * height * 4)
        self.number += 1
        at = struct.calcsize(self.HEAD) + slot * struct.calcsize(self.SLOT)
        self.head[at:at + struct.calcsize(self.SLOT)] = struct.pack(self.SLOT, width, height, self.number)
        self.head[16:32] = struct.pack('<i i q', os.getpid(), 1, room)
        self.head[8:12] = struct.pack('<i', slot)
        self.api.SetEvent(self.fresh)

    def until(self, wanted, seconds=5.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not wanted():
            time.sleep(.005)
        return wanted()

    def test_pictures(self):
        magic, wanted, newest, reading = struct.unpack_from('<I i i i', self.head)
        self.assertEqual((magic, wanted, newest), (0x314c524d, 0, -1))
        place = (ctypes.c_double * 8)(-9000, -9000, 320, 200, 0, 10, 320, 180)      # (off every screen)
        if not self.library.MR_live_place(self.live, place, None, 0x191b20, 1):
            self.skipTest('no graphics device here for a window to draw with')
        self.assertEqual(struct.unpack_from('<I i', self.head)[1], 1)               # the renderer is asked for pictures
        self.write(64, 36, 50, 0)
        self.assertTrue(self.until(lambda: self.library.MR_live_shown(self.live) != 0))
        if self.library.MR_live_shown(self.live) < 0:
            self.skipTest('no graphics device here for a window to draw with')
        self.write(64, 36, 90, 1)
        self.assertTrue(self.until(lambda: self.library.MR_live_shown(self.live) == 2))
        width, height = ctypes.c_uint(), ctypes.c_uint()
        self.assertEqual(self.library.MR_live_last(self.live, None, 0, width, height), 2)
        self.assertEqual((width.value, height.value), (64, 36))
        room = (ctypes.c_ubyte * (64 * 36 * 4))()
        self.assertEqual(self.library.MR_live_last(self.live, room, len(room), width, height), 2)
        self.assertEqual(set(room), {90})
        self.assertEqual(self.library.MR_live_last(self.live, room, 16, width, height), 0)      # (no room for it)
        self.assertEqual(struct.unpack_from('<i', self.head, 12)[0], -1)                        # no slot is held
        # Beside the pictures' usual way: as asked of the renderer.
        self.library.MR_live_place(self.live, place, None, 0x191b20, 2)
        self.assertEqual(struct.unpack_from('<I i', self.head)[1], 2)
        # Put off, no more are asked for; put on again, it counts anew.
        self.library.MR_live_place(self.live, place, None, 0x191b20, 0)
        self.assertEqual(struct.unpack_from('<I i', self.head)[1], 0)
        self.library.MR_live_place(self.live, place, None, 0x191b20, 1)
        self.assertEqual(self.library.MR_live_shown(self.live), 0)
        self.write(64, 36, 30, 2)
        self.assertTrue(self.until(lambda: self.library.MR_live_shown(self.live) == 1))


@unittest.skipUnless(sys.platform == 'win32' and ADAPTER.is_file(), 'the geometry adapter is not built (tools/build_modo_bridge.py)')
class WithinAnother(unittest.TestCase):
    """The plug-in's window as a part of another, as the preview's window has it in Modo: here one of this test's own, off the screen."""
    HEAD, SLOT, write, until = TheWindow.HEAD, TheWindow.SLOT, TheWindow.write, TheWindow.until

    def setUp(self):
        TheWindow.setUp(self)
        if not hasattr(self.library, 'MR_live_within'):
            self.skipTest('geometry adapter with MR_live_within not built (tools/build_modo_bridge.py)')
        self.library.MR_live_within.argtypes = self.library.MR_live_place.argtypes
        user = self.user = ctypes.WinDLL('user32')
        user.CreateWindowExW.restype = ctypes.c_void_p
        user.CreateWindowExW.argtypes = [ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint] + [ctypes.c_int] * 4 + [ctypes.c_void_p] * 4
        user.GetWindow.restype, user.GetWindow.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_uint]
        user.GetWindowLongPtrW.restype, user.GetWindowLongPtrW.argtypes = ctypes.c_longlong, [ctypes.c_void_p, ctypes.c_int]
        for name in ('DestroyWindow', 'IsWindow', 'IsWindowEnabled', 'IsWindowVisible'):
            getattr(user, name).argtypes = [ctypes.c_void_p]
        self.place = (ctypes.c_double * 8)(10, 20, 320, 200, 0, 10, 320, 180)

    def holder(self, clips=True):
        POPUP, VISIBLE, CLIPCHILDREN, UNSEEN = 0x80000000, 0x10000000, 0x02000000, 0x08000080      # (no focus, no button in the taskbar)
        made = self.user.CreateWindowExW(UNSEEN, 'STATIC', '', POPUP | VISIBLE | (CLIPCHILDREN if clips else 0), -9000, -9000, 400, 300, None, None, None, None)
        self.assertTrue(made)
        self.addCleanup(self.user.DestroyWindow, made)
        return made

    def child(self, holder):
        return self.user.GetWindow(holder, 5)       # (GW_CHILD)

    def put(self, holder, on):
        return self.library.MR_live_within(self.live, self.place, holder, 0x191b20, on)

    def test_it_is_made_unseen_and_shown_with_a_picture(self):
        holder = self.holder()
        if not self.put(holder, 0):
            self.skipTest('no graphics device here for a window to draw with')
        self.assertTrue(self.until(lambda: self.child(holder)))
        child = self.child(holder)
        # For the mouse it is not there, and it tells the window that it is in nothing of itself.
        self.assertFalse(self.user.IsWindowVisible(child))
        self.assertFalse(self.user.IsWindowEnabled(child))
        self.assertTrue(self.user.GetWindowLongPtrW(child, -20) & 0x4)
        self.assertTrue(self.put(holder, 1))
        self.write(64, 36, 50, 0)
        self.assertTrue(self.until(lambda: self.library.MR_live_shown(self.live) != 0))
        if self.library.MR_live_shown(self.live) < 0:
            self.skipTest('no graphics device here for a window to draw with')
        self.assertEqual(self.child(holder), child)
        self.assertTrue(self.user.IsWindowVisible(child))
        self.put(holder, 0)
        self.assertTrue(self.until(lambda: not self.user.IsWindowVisible(child)))

    def test_the_window_it_was_in_goes(self):
        first = self.holder()
        if not self.put(first, 0) or not self.until(lambda: self.child(first)):
            self.skipTest('no graphics device here for a window to draw with')
        child = self.child(first)
        self.assertTrue(self.put(first, 1))
        self.write(64, 36, 50, 0)
        self.assertTrue(self.until(lambda: self.library.MR_live_shown(self.live) != 0))
        # In the middle of a drag: it goes too, and its next picture finds nothing to be drawn into.
        self.user.DestroyWindow(first)
        self.write(64, 36, 70, 1)
        self.assertTrue(self.until(lambda: not self.user.IsWindow(child)))
        self.assertFalse(self.put(first, 1))            # (a place in a window that is no more: the preview paints its pictures itself)
        # Where the preview is now, it goes on.
        second = self.holder()
        self.assertTrue(self.put(second, 0))
        self.assertTrue(self.put(second, 1))
        self.write(64, 36, 90, 2)
        self.assertTrue(self.until(lambda: self.library.MR_live_shown(self.live) != 0))
        self.assertGreater(self.library.MR_live_shown(self.live), 0)
        self.assertTrue(self.child(second))

    def test_one_that_paints_over_its_parts_is_refused(self):
        self.assertFalse(self.put(self.holder(clips=False), 0))
        self.assertFalse(self.put(None, 0))


if __name__ == '__main__':
    unittest.main()

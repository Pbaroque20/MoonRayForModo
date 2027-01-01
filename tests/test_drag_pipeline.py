# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A followed MoonLightIPR drag, step by step (the user's drags of 2026-12-16, from about 5 pictures a second to 7 or 8):

- The display transform as a table the session draws a drag's pictures through, so that they come ready to draw
  (display_table.py, moonlightipr/session/display_lut.h, the shared picture display8_beauty).
- The kit's tick timed with the precise clock (a 15.6 ms step of monotonic made a few milliseconds' tick rest 31 ms).
- What a step reads that cannot change while the mouse is held is not read again: the camera rendered through, the
  settings copied cheaply, the display table looked up once."""
import importlib.util
import math
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python/moonray_modo'


def read(path):
    return path.read_text(encoding='utf-8')


def display_table():
    spec = importlib.util.spec_from_file_location('display_table_alone', KIT / 'display_table.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DisplayTable(unittest.TestCase):
    def test_the_lattice_is_laid_in_the_tables_order(self):
        table = display_table()
        pixels, width, height = table.lattice(5)
        self.assertEqual((width, height), (25, 5))
        self.assertEqual(len(pixels), 25 * 5 * 12)
        # The display processor reads rows bottom to top: the first row in is the table's last blue.
        import struct
        first = struct.unpack('<3f', pixels[:12])
        self.assertAlmostEqual(first[2], table.lattice_value(4, 5), places=4)   # stored as a 32-bit float
        self.assertEqual(first[:2], (0.0, 0.0))
        # Its ends: black, and the top the table reaches.
        self.assertEqual(table.lattice_value(0), 0.0)
        self.assertAlmostEqual(table.lattice_value(table.SIZE - 1), table.TOP, places=3)

    def test_the_session_draws_a_drags_pictures_through_it(self):
        session = read(ROOT / 'moonlightipr/session/moonlightipr_session.cpp')
        self.assertIn('drawsItself = [&] { return displayTable.ready() && aovShown < 0 && !passShown && !sharedImage.films(); };', session)
        self.assertIn('if (settings.drag && drawsItself()) {', session)
        self.assertIn('displayImage.publishBytes(generation, "display8_beauty", settings.width, settings.height, 4,', session)
        self.assertIn('if (verb == "display") {', session)
        table = read(ROOT / 'moonlightipr/session/display_lut.h')
        self.assertIn('std::memcmp(tag, "MLT1", 4) != 0', table)
        self.assertIn('if (ready() && path == loaded) return true;', table)
        self.assertIn('settings.drag = drag;', read(ROOT / 'moonlightipr/session/scene_loader.cpp'))

    def test_the_kit_shows_them_as_they_come(self):
        self.assertIn("size=width*height*(4 if key.startswith('display8_') else 12)", read(KIT / 'shared_image.py'))
        render = read(KIT / 'render.py')
        self.assertIn("if packet[1].startswith('display8_'):", render)
        self.assertIn('self.buffers.show_ready(packet[2],packet[3],packet[4])', render)
        cache = read(KIT / 'buffer_cache.py')
        self.assertIn('def show_ready(self,width,height,data):', cache)
        self.assertIn('if self.closed or self.ready_shown:return', cache)
        # An empty table is said too: a display filter looked at takes a drag's steps as numbers (live_filters).
        self.assertIn("if table is not None: self.process.write(('display 0 %s\\n' % table).encode('utf-8'))", read(KIT / 'moonlightipr_session.py'))
        self.assertIn("ready='' if self._filtering(self.buffers.key) else", render)
        self.assertIn('else:self.moonlightipr.display_table=ready', render)


class StepWork(unittest.TestCase):
    def test_the_tick_is_timed_with_the_precise_clock(self):
        panel = read(KIT / 'panel.py')
        began = panel[panel.index('    def _live_tick(self):'):]
        began = began[began.index('began=clock.perf_counter()\n'):]
        # (Right after a move that Modo has had, the rest's end is not waited for: the next chance is a move away, 2027-01-01.)
        self.assertLess(began.index("if began<getattr(self,'_live_rest',0.0)-(self._due_by-ALMOST):"), began.index('self.pace.due()'))
        self.assertIn('done=clock.perf_counter()', panel)

    def test_the_camera_is_kept_while_the_mouse_is_held(self):
        choice = read(KIT / 'camera_choice.py')
        self.assertIn('if held and _HELD[0] is not None:', choice)
        self.assertIn('_HELD[0] = chosen if held else None', choice)

    def test_settings_are_copied_cheaply(self):
        settings = read(KIT / 'scene_settings.py')
        self.assertIn('return _clone(held) if copied else held', settings)
        spec = importlib.util.spec_from_file_location('scene_settings_alone', KIT / 'scene_settings.py')
        self.assertIn('def _clone(value):', settings)

    def test_the_display_table_is_looked_up_once(self):
        self.assertIn("known=self.__dict__.setdefault('_display_tables',{})", read(KIT / 'render.py'))


if __name__ == '__main__':
    unittest.main()

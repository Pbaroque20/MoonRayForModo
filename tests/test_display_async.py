# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A followed drag's pictures reach the screen without waiting on Python's lock, on repeated conversions or on the
pipes (the user's drags of 2026-12-16: a picture took 150 to 185 ms from its arrival to ready to draw, of which the
conversion itself was 21 to 34 ms).

- A render with the same buffer shown the same way chooses nothing: choosing dropped the conversion under way and
  converted the picture already up again (render.py; it was done for drafts alone).
- Pictures in memory are converted through Qt's process pipes on Modo's own thread (display_async), not a thread that
  first waits for Python's lock.
- Where the runtime's display processor takes it, the picture goes in and comes out through shared memory, and the pipes
  carry a few bytes (native-port/modo_display_stream.cpp, the request tagged modo-display-shared-v1)."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python/moonray_modo'


def read(path):
    return path.read_text(encoding='utf-8')


class DisplayAsync(unittest.TestCase):
    def test_the_same_buffer_is_not_chosen_again(self):
        render = read(KIT / 'render.py')
        self.assertIn("if not (chosen==self.buffers.key and dict(shown)==self.buffers.display):", render)
        self.assertIn("else:self._select_view(chosen)", render)
        self.assertNotIn("if not (snapshot.get('_draft') and chosen==self.buffers.key", render)

    def test_pictures_in_memory_go_through_the_stream(self):
        cache = read(KIT / 'buffer_cache.py')
        self.assertIn("self.worker=self.stream.convert(pixels,width,height,kind,display,frame['runtime'],self._converted);return", cache)
        self.assertIn("if self.stream is not None:self.stream.stop()", cache)
        stream = read(KIT / 'display_async.py')
        self.assertNotIn('QThread', stream)
        self.assertIn('display_stream.command(kind, settings, runtime)', stream)
        # Both paths start the processor the same way.
        self.assertIn('args,signature=command(kind,settings,runtime)', read(KIT / 'display_stream.py'))

    def test_shared_memory_request(self):
        stream = read(KIT / 'display_async.py')
        self.assertIn("SHARED = b'modo-display-shared-v1'", stream)
        self.assertIn('if shares(runtime):', stream)
        self.assertIn("if status == 2 and self.shared is not None", stream)
        processor = read(ROOT / 'native-port/modo_display_stream.cpp')
        self.assertIn('static const char sharedRequest[]="modo-display-shared-v1";', processor)
        self.assertIn('uint32_t response[]={2,w,h};', processor)
        # A file's path is still a file request: the text is read once, then told apart by its tag.
        self.assertIn('if(request.compare(0,sizeof(sharedRequest)-1,sharedRequest)==0){', processor)
        self.assertIn('const std::string& path=request;', processor)

    def test_the_wait_is_said_part_by_part(self):
        timing = read(KIT / 'drag_timing.py')
        for part in ("('queued',", "('convert',", "('handover',", "('to_start',", "('in_start',"):
            self.assertIn(part, timing)


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The preview's display process (native-port/modo_display_stream.cpp) uses every core: a MoonLightIPR drag's pictures
each go through it, and on 2 threads a 1920x1080 picture with the ACES view took 327 ms, which stalled drags on the
mosquito scene (the user, 2026-12-05); on every core, 121 ms, the same picture byte for byte."""
import os
import struct
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'native-port/modo_display_stream.cpp'
RUNTIME = os.environ.get('MOONRAY_TEST_RUNTIME')


class DisplayStreamThreads(unittest.TestCase):
    def setUp(self):
        self.text = SOURCE.read_text(encoding='utf-8')

    def test_every_core_for_oiio(self):
        self.assertNotIn('attribute("threads",2)', self.text)
        self.assertIn('attribute("threads",int(std::max(2u,std::thread::hardware_concurrency())))', self.text)

    def test_pixel_loops_on_every_core_and_decided_once(self):
        self.assertEqual(self.text.count('parallelRange('), 3)  # the helper, the colour loop, the 8-bit loop
        self.assertIn('const bool toRec709=', self.text)
        self.assertNotIn('ImageBuf::ConstIterator<float> p(source)', self.text)

    def test_the_image_library_is_shut_down_on_every_way_out(self):
        # Its threads left to Windows, about one run in three never ended (2026-12-23): a Modo that crashed left the
        # process behind. An object of main's own does it, so that no return can go round it, and it is main's first,
        # so that it goes after all that uses the library.
        self.assertIn('~ImageLibraryThreads(){OIIO::shutdown();}', self.text)
        main = self.text[self.text.index('int main('):]
        self.assertLess(main.index('ImageLibraryThreads last;'), main.index('_setmode('))
        for way in ('std::exit(', '_exit(', 'quick_exit(', 'abort()'):
            self.assertNotIn(way, self.text)

    @unittest.skipUnless(RUNTIME, 'MOONRAY_TEST_RUNTIME names no runtime')
    def test_it_always_ends_with_its_pipe(self):
        sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
        from moonray_modo import native
        command = [str(Path(RUNTIME) / 'modo_display_stream.exe'), 'beauty', 'raw', '0', 'rec709', '', 'display', '', '', '', '', '1 0 0 0 1 0 0 0 1']
        environment = native.environment(Path(RUNTIME))
        picture = struct.pack('<III', 2, 2, 0) + struct.pack('<12f', *[.5] * 12)
        # Nothing sent, two pictures, and a request it refuses: 0, 0 and its exit 4.
        cases = [(b'', 0, 0), (picture * 2, 0, 56), (struct.pack('<III', 0, 0, 0), 4, None)] * 8

        def ended(case):
            data, code, size = case
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=environment, creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                out, _ = process.communicate(data, timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                return 'still running'
            return 'ended' if process.returncode == code and size in (None, len(out)) else 'exit %s, %d bytes' % (process.returncode, len(out))

        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(set(pool.map(ended, cases)), {'ended'})


if __name__ == '__main__':
    unittest.main()

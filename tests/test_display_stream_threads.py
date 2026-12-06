# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The preview's display process (native-port/modo_display_stream.cpp) uses every core: a MoonLightIPR drag's pictures
each go through it, and on 2 threads a 1920x1080 picture with the ACES view took 327 ms, which stalled drags on the
mosquito scene (the user, 2026-12-05); on every core, 121 ms, the same picture byte for byte."""
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'native-port/modo_display_stream.cpp'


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


if __name__ == '__main__':
    unittest.main()

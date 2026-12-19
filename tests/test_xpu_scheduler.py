# SPDX-License-Identifier: Apache-2.0
"""Guard the native XPU tile order and pass schedule against kit overrides."""
import json
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = json.loads((ROOT / 'patches/native-windows/sources.json').read_text(encoding='utf-8'))['repositories']['moonray']
MOONRAY = ROOT / SOURCE['path']
RNDR = Path('lib/rendering/rndr')


@unittest.skipUnless(shutil.which('git') and (MOONRAY / '.git').exists(), 'Requires the MoonRay source checkout')
class XpuScheduler(unittest.TestCase):
    def compare(self, file, start=None, end=None):
        path = RNDR / file
        linux = subprocess.check_output(['git', '-C', str(MOONRAY), 'show',
                                         SOURCE['commit'] + ':' + path.as_posix()]).decode('utf-8')
        windows = (MOONRAY / path).read_text(encoding='utf-8')
        def section(text):
            a = text.index(start) if start else 0
            b = text.index(end, a) if end else len(text)
            return text[a:b]
        self.assertEqual(section(linux), section(windows), file)

    def test_native_tile_order_and_work_distribution(self):
        for source in ('TileScheduler.cc', 'TileScheduler.h', 'TileWorkQueue.cc', 'TileWorkQueue.h'):
            with self.subTest(source=source):
                self.compare(source)

    def test_progressive_pass_release(self):
        self.compare('RenderFrame.cc', 'RenderDriver::progressiveRenderFrame(', 'RenderDriver::realtimeRenderFrame(')

    def test_render_mode_defaults(self):
        self.compare('RenderContext.cc', '    fs->mLockFrameNoise =', '    default:\n        MNRY_ASSERT(0);')

    def test_tile_generation_and_tls_setup(self):
        self.compare('RenderDriver.cc', '    // Update tiles as needed.', '    // Initialize DisplayFilterDriver')


if __name__ == '__main__':
    unittest.main()

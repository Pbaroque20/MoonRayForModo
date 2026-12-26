# SPDX-License-Identifier: Apache-2.0
"""Keep upstream tile algorithms and pass release intact across the XPU scheduling choice."""
import json
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = json.loads((ROOT / 'patches/native-windows/sources.json').read_text(encoding='utf-8'))['repositories']['moonray']
MOONRAY = ROOT / SOURCE['path']
RNDR = Path('lib/rendering/rndr')
SETTLED_FILTERS = (('''            // Modo: with XPU the filters are made at each pass's end (renderPasses), so there has to be one.
            const bool modoSettled = modoSettledFilters() && modoTileWork()->enabled();
            if (modoSettled && modoPassPreview()->enabled.load() &&
                driver->getDisplayFilterDriver().hasDisplayFilters()) clampPasses = true;
''', ''), ('if (hasDisplayFilters && !modoSettled) {', 'if (hasDisplayFilters) {'))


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
        actual = section(windows)
        if file == 'RenderFrame.cc':
            # A single Windows-only addition clamps to drained pass boundaries.
            # The remaining Linux pass loop must still match the pinned source.
            guard = '            if (modoPassPreview()->enabled.load() && modoGroupedTiles(true)) clampPasses = true;\n'
            self.assertEqual(actual.count(guard), 1)
            actual = actual.replace(guard, '')
            # And the display filters made where all light is in (settled-filters.moonray.patch, a source override): a
            # pass has an end of its own while there are any, and they are not made here again.
            for ours, linux_has in SETTLED_FILTERS:
                self.assertEqual(actual.count(ours), 1)
                actual = actual.replace(ours, linux_has)
        self.assertEqual(section(linux), actual, file)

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

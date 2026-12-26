# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The preview's display filters made of a tile once its light is in (the user, 2026-12-24: "also XPU seems to leave black
squares"): MoonRay's own filtered a tile as its camera rays were sent off, and showed it dark until the pass after."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import native

FEATURES = ROOT / 'patches/native-windows/features'
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'

# The count of a tile's work, as the renderer keeps it: a worker (Producer) sends off a tile's rays, each of which ends
# later, in another thread's queue.
WORK = r'''
#include "modo_tile_work.h"
#include <cstdio>
struct Path { struct { unsigned mPixel; } mSubpixel; };
struct Entry { unsigned mPixel; };
static int bad = 0;
static void is(bool held, const char *what) { if (!held) { std::printf("not so: %s\n", what); bad = 1; } }
int main() {
    ModoTileWork work; ModoTileWork::Snapshot seen;
    is(!work.enabled(), "off before a frame"); is(work.drained(), "drained when off");
    { ModoTileWork::Producer none(work, 0, 0); }
    work.reset(20, 9);   // 3 x 2 tiles, the last ones partly outside the picture
    is(work.enabled(), "on in a frame"); is(work.drained(), "nothing yet");
    const unsigned pixel = (8u << 16) | 17u;   // x 17, y 8: the last tile
    Path path; path.mSubpixel.mPixel = pixel; Path *rays[] = {&path}; Entry entries[] = {{pixel}, {pixel}};
    { ModoTileWork::Producer worker(work, 16, 8);
      work.submit(pixel); work.before(seen); is(!work.resting(seen, 16, 8), "a worker is on it"); is(work.resting(seen, 0, 0), "another tile is at rest"); }
    work.before(seen); is(!work.resting(seen, 16, 8), "its ray is out"); is(!work.drained(), "a ray is out");
    work.submitEntries(2, entries); work.finishRays(1, rays);
    work.before(seen); is(!work.resting(seen, 16, 8), "its light is on the way");
    work.finish(pixel, 2); is(!work.resting(seen, 16, 8), "it was not at rest as it was looked at");
    work.before(seen); is(work.resting(seen, 16, 8), "all its light is in"); is(work.drained(), "all is in");
    { ModoTileWork::Producer again(work, 16, 8); }
    is(!work.resting(seen, 16, 8), "it was worked on since, though that is over");
    work.submit(pixel); is(!work.drained(), "a count gone wrong"); work.settle(); is(work.drained(), "set right between passes");
    work.before(seen); is(work.resting(seen, 16, 8), "and at rest");
    return bad;
}
'''


class SettledFilters(unittest.TestCase):
    def test_the_preference_tells_moonray(self):
        keys = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/preferences.py').read_text(encoding='utf-8')
        self.assertIn("'settled_filters': (True, bool),", keys)
        for on in (True, False):
            with mock.patch.object(native, 'settled_filters', lambda: on):
                self.assertEqual(native.environment(ROOT / 'none')['MOONRAY_MODO_SETTLED_FILTERS'], '1' if on else '0')
        # Changed, it starts the session again: MoonRay reads it as it starts.
        told = []
        for on in (True, False):
            with mock.patch.object(native, 'settled_filters', lambda: on):
                told.append(native.source_switches())
        self.assertNotEqual(*told)

    def test_it_has_its_checkbox(self):
        sheet = (ROOT / 'kit/MoonRayForModo/preferences.cfg').read_text(encoding='utf-8')
        control = sheet[sheet.index('cmd moonray.pref.settledFilters ?'):]
        control = control[:control.index('</list>')]
        self.assertIn('Display filters wait for the light', control)
        self.assertIn('Off, as MoonRay itself does', control)
        commands = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_preferences.py').read_text(encoding='utf-8')
        self.assertIn("lx.bless(switch('settled_filters'),'moonray.pref.settledFilters')", commands)

    def test_it_is_a_patch_of_its_own(self):
        series = json.loads((FEATURES / 'series.json').read_text(encoding='utf-8'))['patches']
        self.assertIn({'patch': 'settled-filters.moonray.patch', 'repo': 'upstream/openmoonray/moonray/moonray'}, series)
        patch = (FEATURES / 'settled-filters.moonray.patch').read_text(encoding='utf-8')
        self.assertEqual(re.findall(r'^\+\+\+ b/(.*)$', patch, re.M),
                         ['lib/rendering/pbr/core/PbrTLState.cc', 'lib/rendering/rndr/Film.cc', 'lib/rendering/rndr/RenderFrame.cc',
                          'lib/rendering/rndr/RenderFramePasses.cc'])
        added = '\n'.join(line[1:] for line in patch.splitlines() if line.startswith('+') and not line.startswith('+++'))
        # Every tile at a pass's end, whose marks MoonRay now and then loses, the picture's last one with them.
        self.assertIn('driver->mDisplayFilterDriver.requestAllTilesUpdate();\n            runDisplayFiltersEndOfPass(driver, fs);', added)
        self.assertIn('getTiles()->size() - (modoSettledFilters() ? 0u : 1u)', added)
        # Off, and in a render to a file, a tile's filters run where MoonRay runs them.
        self.assertIn('if (!modoSettledFilters() || !modoTileWork()->enabled()) {\n            runDisplayFiltersTile(', added)
        # On unless its variable is 0, as every source override.
        held = (ROOT / 'native-port/modo_pass_preview.h').read_text(encoding='utf-8')
        self.assertIn('std::getenv("MOONRAY_MODO_SETTLED_FILTERS");\n        return !value || value[0] != \'0\';', held)
        notes = (ROOT / 'patches/native-windows/README.md').read_text(encoding='utf-8')
        self.assertIn('## `features/settled-filters.moonray.patch`', notes)

    def test_the_session_shows_a_buffer_of_a_pass_that_has_ended(self):
        session = (ROOT / 'native-port/persistent_session.inc').read_text(encoding='utf-8')
        self.assertIn('passView.read(key, output, seenOutput, repeat)', session)
        self.assertIn('modoOutputPicture(', session)

    @unittest.skipUnless(COMPILER.is_file(), 'Requires the build tools')
    def test_a_tile_is_at_rest_once_all_its_light_is_in(self):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder, 'work.cc'), Path(folder, 'work.exe')
            source.write_text(WORK, encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
            built = subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-I', str(ROOT / 'native-port'), str(source), '-o', str(program)],
                                   capture_output=True, text=True, env=env)
            self.assertEqual(built.returncode, 0, built.stderr[-2000:])
            ran = subprocess.run([str(program)], capture_output=True, text=True, env=env)
            self.assertEqual((ran.returncode, ran.stdout), (0, ''))


if __name__ == '__main__':
    unittest.main()

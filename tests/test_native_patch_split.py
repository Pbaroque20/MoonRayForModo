# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""OpenMoonRay's changes as patches: each repository's base patch holds the Windows build, and every change of the kit's
own is a patch of its own in patches/native-windows/features, applied after the base in series.json's order (the user,
2026-12-18: "we should streamline the older overrides into their own patches"; tools/split_native_patches.py split the
older ones out of the base, each line given to the port script that made it, and checked them to rebuild the tree)."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATCHES = ROOT / 'patches/native-windows'
FEATURES = PATCHES / 'features'
MOONRAY = ROOT / 'upstream/openmoonray/moonray/moonray'


def series():
    return json.loads((FEATURES / 'series.json').read_text(encoding='utf-8'))['patches']


def sources():
    return json.loads((PATCHES / 'sources.json').read_text(encoding='utf-8'))['repositories']


def added(path):
    return ''.join(line for line in path.read_text(encoding='utf-8').splitlines(True)
                   if line.startswith('+') and not line.startswith('+++'))


class Series(unittest.TestCase):
    def test_every_patch_in_the_series_is_there_and_names_its_repository(self):
        paths = {entry['path'] for entry in sources().values()}
        for entry in series():
            text = (FEATURES / entry['patch']).read_text(encoding='utf-8')
            self.assertTrue(text.startswith('diff --git a/'), entry['patch'])
            self.assertIn(entry['repo'], paths, entry['patch'])
            if entry.get('split'):
                self.assertTrue(entry.get('script') or entry.get('commit'), entry['patch'])
                if entry.get('script'):
                    self.assertTrue((ROOT / entry['script']).is_file(), entry['script'])
        self.assertEqual(sorted(p.name for p in FEATURES.glob('*.patch')), sorted(e['patch'] for e in series()))

    def test_the_split_patches_come_before_the_series_own(self):
        split = [bool(e.get('split')) for e in series()]
        self.assertEqual(split, sorted(split, reverse=True))
        self.assertGreater(sum(split), 50)


class OverridesInPatchesOfTheirOwn(unittest.TestCase):
    def test_no_base_patch_reads_a_switch(self):
        # Every MoonRay Source Override is behind a MOONRAY_MODO_ switch: none is read in a base patch.
        for name, entry in sources().items():
            if entry.get('patch'):
                self.assertNotIn('MOONRAY_MODO_', added(ROOT / entry['patch']), name)

    def test_the_changes_no_script_of_their_own_made_have_patches_too(self):
        names = {e['patch'] for e in series()}
        for patch, switch in (('usd-specular.moonray.patch', 'MOONRAY_MODO_USD_SPECULAR'),
                              ('opaque-alpha.moonray.patch', 'MOONRAY_MODO_OPAQUE_ALPHA'),
                              ('transmission-roughness.moonshine.patch', 'MOONRAY_MODO_TRANSMISSION_ROUGHNESS'),
                              ('auto-xpu.moonray.patch', 'MOONRAY_MODO_AUTO_XPU'),
                              ('cl1-pool-scale.moonray.patch', 'MOONRAY_MODO_CL1_POOL_SCALE')):
            self.assertIn(patch, names)
            self.assertIn(switch, added(FEATURES / patch), patch)
        toon = added(FEATURES / 'toon-lines.moonshine.patch')
        for attribute in ('close_line_gaps', 'output_mode', 'ink_color', 'smooth_lines'):
            self.assertIn(attribute, toon)
        self.assertIn('requestDrain', added(FEATURES / 'drain.moonray.patch'))

    def test_moonshine_has_no_base_patch(self):
        # MoonShine's changes are all the kit's own (Toon lines, transmission roughness, rounded edges).
        self.assertNotIn('patch', sources()['moonshine'])
        self.assertFalse((PATCHES / 'moonshine.patch').exists())


class Tools(unittest.TestCase):
    def test_the_kit_package_carries_the_feature_patches(self):
        self.assertIn("patches.rglob('*')", (ROOT / 'tools/package_kit.py').read_text(encoding='utf-8'))

    def test_export_does_not_put_the_features_back_into_the_base(self):
        text = (ROOT / 'tools/export_native_patches.py').read_text(encoding='utf-8')
        self.assertIn("SPLIT = {'cmake_modules', 'scene_rdl2', 'moonray', 'mcrt_denoise', 'moonshine'}", text)
        self.assertIn("'tools/apply_feature_patches.py'), '--verify'", text)

    @unittest.skipUnless((MOONRAY / 'CMakeLists.txt').is_file(), 'no OpenMoonRay source here')
    def test_the_source_tree_is_its_patches(self):
        # The tree MoonRay is built from has every patch, and nothing else (it once lacked rotation blur's two).
        done = subprocess.run([sys.executable, str(ROOT / 'tools/apply_feature_patches.py'), '--verify'],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == '__main__':
    unittest.main()

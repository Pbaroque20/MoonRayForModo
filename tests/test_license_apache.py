"""The license from release 0.6: the Apache License 2.0 (it was MIT), with an SPDX header on every source file of
MoonLightIPR, XPU2 (and XPU2 Rhea's session and Rhizome), Rhea, the kit, the plugin's MoonRay shaders and Modo plugin, the
tools and the tests (tools/add_spdx_headers.py)."""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class LicenseApache(unittest.TestCase):
    def test_license_files_are_apache(self):
        for name in ('LICENSE', 'moonlightipr/LICENSE', 'kit/MoonRayForModo/LICENSE.txt', 'rhea/LICENSE', 'xpu2/interactive/LICENSE'):
            text = (ROOT / name).read_text(encoding='utf-8')
            self.assertIn('Apache License', text, name)
            self.assertIn('Version 2.0, January 2004', text, name)
            self.assertNotIn('MIT License', text, name)
        for name in ('NOTICE', 'kit/MoonRayForModo/NOTICE.txt'):
            self.assertIn('Apache License, Version 2.0', (ROOT / name).read_text(encoding='utf-8'), name)

    def test_every_source_file_has_its_header(self):
        done = subprocess.run([sys.executable, str(ROOT / 'tools/add_spdx_headers.py'), '--check'], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout[-2000:])

    def test_no_mit_identifier_left_in_our_code(self):
        found = subprocess.run(['git', '-C', str(ROOT), 'grep', '-l', 'SPDX-License-Identifier: ' + 'MIT', '--', ':!upstream', ':!tests/test_license_apache.py'],
                               capture_output=True, text=True).stdout.split()
        self.assertEqual(found, [])

    def test_about_names_the_license(self):
        about = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/about.py').read_text(encoding='utf-8')
        self.assertNotIn('MIT License', about)
        self.assertEqual(about.count('Apache License 2.0'), 6)   # the plugin, MoonRay, MoonLightIPR, XPU2, Rhea, Rhizome


if __name__ == '__main__':
    unittest.main()

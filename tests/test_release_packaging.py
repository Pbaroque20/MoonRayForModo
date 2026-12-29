# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What a release package ships beside the kit's tracked files (tools/package_development_release.py takes the kit's bin
files one by one), the one third-party text it carries (THIRD_PARTY.md, shipped as the kit's THIRD_PARTY.txt), and that a
release whose kit takes an older one's runtime for its own holds that very runtime."""
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]


def read(relative):
    return (ROOT / relative).read_text(encoding='utf-8')


class ReleasePackaging(unittest.TestCase):
    def test_the_kit_ships_the_live_procedural_previews_and_the_sdk_notice(self):
        # No release up to 0.6.3.2 had them (the user, 2026-12-12: "yes" to shipping them).
        packager = read('tools/package_development_release.py')
        # The kit's own copy, the one file of its bin in Git: the package holds what the release commit does.
        self.assertIn("preview=ROOT/'kit/MoonRayForModo/bin/modo_procedural_preview.dll'", packager)
        tracked = subprocess.run(['git', 'ls-files', 'kit/MoonRayForModo/bin'], cwd=ROOT, capture_output=True, text=True).stdout
        self.assertIn('kit/MoonRayForModo/bin/modo_procedural_preview.dll', tracked.splitlines())
        self.assertIn("kit[prefix+'bin/modo_procedural_preview.dll']=preview", packager)
        self.assertIn("kit[prefix+'bin/SDK-NOTICE.txt']=ROOT/'native-modo/SDK-NOTICE.txt'", packager)
        # What the kit loads.
        self.assertIn("LIBRARY = 'modo_procedural_preview.dll'", read('kit/MoonRayForModo/python/moonray_modo/node_previews.py'))
        self.assertIn('The Foundry Group LLC', read('native-modo/SDK-NOTICE.txt'))
        # The package check fails a package without them.
        check = read('tools/check_release_package.py')
        for name in ('bin/modo_procedural_preview.dll', 'bin/SDK-NOTICE.txt'):
            self.assertIn("'%s'" % name, check)

    def test_a_release_said_to_hold_an_older_ones_runtime(self):
        sys.path.insert(0, str(ROOT / 'tools'))
        self.addCleanup(sys.path.remove, str(ROOT / 'tools'))
        import package_development_release as packager
        files = {'MoonRayForModo/runtime/moonray.exe': {'sha256': 'a' * 64, 'bytes': 3}, 'MoonRayForModo/runtime/LICENSE': {'sha256': 'b' * 64, 'bytes': 1}}
        with tempfile.TemporaryDirectory() as held:
            def packed(version, files):
                path = pathlib.Path(held) / ('%s-%d.zip' % (version, len(list(pathlib.Path(held).iterdir()))))
                with zipfile.ZipFile(path, 'w') as archive:
                    archive.writestr('MoonRayForModo/MoonRayForModo-%s-windows-runtime-manifest.json' % version, json.dumps({'version': version, 'files': files}))
                return path
            before = packed('0.9.1', files)
            packager.check_same_runtime(packed('0.9.2', files), '0.9.2', before, '0.9.1')
            for other in (dict(files, **{'MoonRayForModo/runtime/moonray.exe': {'sha256': 'c' * 64, 'bytes': 3}}),
                          dict(files, **{'MoonRayForModo/runtime/new.dll': {'sha256': 'd' * 64, 'bytes': 3}}), dict(list(files.items())[:1])):
                with self.assertRaisesRegex(ValueError, 'the runtime of 0.9.2 is that of 0.9.1, but 1 files differ'):
                    packager.check_same_runtime(packed('0.9.2', other), '0.9.2', before, '0.9.1')
        # Asked for each release that is packed.
        self.assertIn('older=SAME_RUNTIME.get(version)', read('tools/package_development_release.py'))

    def test_one_third_party_text(self):
        # The package's THIRD_PARTY.txt is THIRD_PARTY.md, and an install copies the kit's own THIRD_PARTY.txt. The two had
        # drifted: 0.6.3.2 shipped without XPU2's OpenQMC credit and Rhizome's.
        self.assertIn("('THIRD_PARTY.md','THIRD_PARTY.txt')", read('tools/package_development_release.py'))
        self.assertEqual(read('THIRD_PARTY.md'), read('kit/MoonRayForModo/THIRD_PARTY.txt'))

    def test_it_credits_what_the_release_holds(self):
        text = read('THIRD_PARTY.md')
        start = text.index('## OpenQMC')
        openqmc = text[start:text.index('\n## ', start + 3)]
        # MoonLightIPR's alone from 0.6.4: XPU2's OpenQMC draws were removed (they made no difference to its noise).
        self.assertIn('MoonLightIPR', openqmc)
        self.assertIn('runtime/moonlightipr/licenses/', openqmc)
        self.assertNotIn('runtime-xpu2/OPENQMC_LICENSE.txt', openqmc)
        self.assertNotIn('OPENQMC_LICENSE', read('xpu2/interactive/build_session.py'))
        self.assertIn('`bin/SDK-NOTICE.txt`', text)
        # Rhea in XPU2 has no Delaunator code since its probe frames went (2026-12-12): its notice stays with rhea/'s tools.
        self.assertIn('`rhea/DELAUNATOR_LICENSE.txt`. Rhea in XPU2 uses none of it.', text)
        self.assertNotIn('ISC License, Copyright (c) 2026, Mapbox', text)
        self.assertIn('## Rhizome', text)
        self.assertIn('## ISPC Texture Compressor', text)


if __name__ == '__main__':
    unittest.main()

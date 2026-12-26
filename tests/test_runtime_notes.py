# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A runtime and the notes beside its files. The user, 2026-12-25: a library put into the kit without its new hash in
modo-crypto-categories.json had every scene with two Cryptomattes refused ("Multiple Cryptomatte categories require a
matching category-enabled runtime"), and a moonray.exe put in without its note left XPU2 out, with nothing to say why."""
import hashlib
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python'
for path in (str(KIT), str(ROOT / 'tests')):
    if path not in sys.path:
        sys.path.insert(0, path)
from moonray_modo import kept_answers, native, rdla

LIBRARIES = ('libscene_rdl2.dll', 'librendering_rndr.dll')


class SeveralCryptomattes(unittest.TestCase):
    """native.supports_crypto_categories asks the libraries, not the note of their hashes."""
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder = Path(held.name).resolve()
        # The answers kept from one Modo to the next, in a folder of the test's own.
        patched = mock.patch.dict(os.environ, {'LOCALAPPDATA': held.name})
        patched.start()
        self.addCleanup(patched.stop)
        self.forget()
        self.addCleanup(self.forget)

    def forget(self):
        kept_answers._held.clear()
        kept_answers._asking.clear()
        native._crypto_capability.cache_clear()

    def runtime(self, scene=b'.. modo_material_id ..', rendering=b'.. modo_material_id modo_asset_id ..', noted=None):
        for name, data in zip(LIBRARIES, (scene, rendering)):
            (self.folder / name).write_bytes(data)
        if noted is not None:
            (self.folder / 'modo-crypto-categories.json').write_text(json.dumps({'version': 1, 'sha256': dict.fromkeys(LIBRARIES + ('moonray.exe',), noted)}))
        return self.folder

    def test_a_note_out_of_date_refuses_nothing(self):
        self.assertTrue(native.supports_crypto_categories(self.runtime(noted=hashlib.sha256(b'the library before').hexdigest())))

    def test_no_note_at_all(self):
        self.assertTrue(native.supports_crypto_categories(self.runtime()))

    def test_libraries_without_them(self):
        self.assertFalse(native.supports_crypto_categories(self.runtime(rendering=b'an older library')))
        self.forget()
        self.assertFalse(native.supports_crypto_categories(self.runtime(scene=b'an older library')))
        self.assertFalse(native.supports_crypto_categories(self.folder / 'no such runtime'))

    def test_a_file_that_could_not_be_read_is_asked_again(self):
        self.runtime()
        with mock.patch.object(Path, 'read_bytes', side_effect=PermissionError('held by a scanner')):
            self.assertFalse(native.supports_crypto_categories(self.folder))
        # The next Modo: nothing kept says no.
        self.forget()
        self.assertTrue(native.supports_crypto_categories(self.folder))

    def test_asked_once_for_the_files_as_they_stand(self):
        self.runtime()
        self.assertTrue(native.supports_crypto_categories(self.folder))
        self.forget()
        with mock.patch.object(native, '_crypto_inside', side_effect=AssertionError('read again')):
            self.assertTrue(native.supports_crypto_categories(self.folder))

    def test_the_runtimes_here(self):
        found = [folder for folder in (ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime', ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime/avx2')
                 if (folder / LIBRARIES[1]).is_file()]
        if not found:
            self.skipTest('no built runtime here')
        for folder in found:
            self.assertTrue(native.supports_crypto_categories(folder), folder)

    def test_a_refusal_says_what_to_do(self):
        scene = {'camera': {'matrix': rdla.IDENTITY, 'film_mm': 36, 'focal_mm': 50}, 'lights': [], 'materials': {}, 'meshes': [],
                 'custom_aovs': [{'name': c, 'kind': 'cryptomatte', 'category': c} for c in ('object', 'material')]}
        with self.assertRaisesRegex(ValueError, "writes one in a render. Keep one of them in the scene's outputs, or choose the kit's own runtime"):
            rdla.scene_text(scene, 16, 16, 1, 0, 'test.exr')


class NotKeptLoaded(unittest.TestCase):
    """persistent.tell_not_kept: why the preview is MoonRay XPU's where XPU2 is chosen."""
    def setUp(self):
        from test_bucket_settings import persistent_session
        found = persistent_session().__init__.__globals__
        self.persistent = types.SimpleNamespace(**{name: found[name] for name in ('tell_not_kept', 'NOT_KEPT', '_SUPPORTED', 'native')})
        self.persistent._SUPPORTED.clear()
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder = Path(held.name)
        (self.folder / 'moonray.exe').write_bytes(b'moonray')
        chosen = mock.patch.object(self.persistent.native, 'xpu2', return_value=True)
        chosen.start()
        self.addCleanup(chosen.stop)

    def note(self, exe):
        (self.folder / 'modo-session.json').write_text(json.dumps({'protocol': 1, 'executable_sha256': hashlib.sha256(exe).hexdigest()}))

    def test_said_once(self):
        self.note(b'the moonray before')
        snapshot = {'execution_mode': 'xpu', 'warnings': ['another']}
        self.persistent.tell_not_kept(snapshot, self.folder)
        self.persistent.tell_not_kept(dict(snapshot), self.folder)
        self.assertEqual(snapshot['warnings'], ['another', self.persistent.NOT_KEPT])
        self.assertIn('XPU2 is not used', self.persistent.NOT_KEPT)

    def test_nothing_where_it_is_kept_or_xpu2_has_no_part(self):
        self.note(b'moonray')
        snapshot = {'execution_mode': 'xpu'}
        self.persistent.tell_not_kept(snapshot, self.folder)
        self.assertNotIn('warnings', snapshot)
        self.note(b'the moonray before')
        self.persistent._SUPPORTED.clear()
        for mode in ('vectorized', 'scalar'):
            snapshot = {'execution_mode': mode}
            self.persistent.tell_not_kept(snapshot, self.folder)
            self.assertNotIn('warnings', snapshot)
        with mock.patch.object(self.persistent.native, 'xpu2', return_value=False):
            snapshot = {'execution_mode': 'xpu'}
            self.persistent.tell_not_kept(snapshot, self.folder)
            self.assertNotIn('warnings', snapshot)

    def test_told_by_the_preview_and_the_report(self):
        said = (KIT / 'moonray_modo/render.py').read_text(encoding='utf-8')
        self.assertIn('if persistent_preview and not output and not moonlightipr and not linear_preview:tell_not_kept(snapshot,runtime)', said)
        self.assertIn("'MoonRay kept loaded', 'no: moonray.exe is not the one modo-session.json was written for", (KIT / 'moonray_modo/engine_report.py').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()

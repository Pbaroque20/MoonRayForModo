# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Report a Problem with the scene: a Scene section (the scene in numbers, no item's name), the scene itself packed
for sending (Package for Render's packing, textures in or left out, no path of the artist's machine left in it), and
Email Report (a message to the plugin's author with the report and the package to attach). The user, 2026-12-21: "is it
possible to add scene information and scene data into the report, so that the user can transfer the scene directly
into an email?"; the address his site's contact form sends to (2026-12-22)."""
import json
import shutil
import sys
import tempfile
import types
import unittest
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import engine_report as er, rdla, render_package as rp


class ReportSections(unittest.TestCase):
    def test_the_scene_and_its_package_come_after_the_setup(self):
        text = er.compose('CUDA error 719', '', [('Preview', 'XPU2')], 'log', 'terminal', scene_rows=[('Meshes', '143')],
                          package='`moonray-scene-1.zip`, 12.0 MB.')
        order = [text.index(s) for s in ('### Setup', '### Scene\n', '- **Meshes:** 143', '### Scene package', '### Render Log')]
        self.assertEqual(order, sorted(order))

    def test_without_them_the_report_is_as_before(self):
        text = er.compose('x', '', [], '', '')
        self.assertNotIn('### Scene', text)

    def test_package_words(self):
        small = {'name': 'moonray-scene-1.zip', 'bytes': 5 << 20, 'textures': 3, 'texture_bytes': 9 << 20, 'with_textures': True, 'missing': 0}
        self.assertEqual(er.package_words(small), '`moonray-scene-1.zip`, 5.0 MB, with its 3 texture files.')
        left = dict(small, with_textures=False, missing=2)
        self.assertIn('its 3 texture files (9.0 MB) left out', er.package_words(left))
        self.assertIn('2 files the scene names not found on this machine', er.package_words(left))
        large = dict(small, bytes=900 << 20)
        self.assertIn('Too large for most e-mail', er.package_words(large))
        self.assertEqual(er.package_words(None), '')


class Email(unittest.TestCase):
    def test_addressed_to_the_author_with_the_report_to_attach(self):
        body = er.email_body("CUDA error 719 (an unspecified launch failure, after XPU2's path tracing)\nmore",
                             [('Graphics card', 'RTX 4090')], 'engine-report-1.md',
                             {'name': 'moonray-scene-1.zip', 'bytes': 1 << 20})
        self.assertIn("What happened: CUDA error 719 (an unspecified launch failure, after XPU2's path tracing)", body)
        self.assertNotIn('more', body)
        self.assertIn('- Graphics card: RTX 4090', body)
        self.assertIn('Attached: the full report, engine-report-1.md', body)
        self.assertIn('Attached: the scene, moonray-scene-1.zip.', body)
        url = er.mailto('[Engine report] XPU2: CUDA error 719', body)
        self.assertTrue(url.startswith('mailto:contact@tobarmediadesign.com?'))
        query = urllib.parse.parse_qs(url.split('?', 1)[1])
        self.assertEqual(query['subject'], ['[Engine report] XPU2: CUDA error 719'])
        self.assertEqual(query['body'], [body])

    def test_a_scene_too_large_is_sent_by_link(self):
        body = er.email_body('x', [], 'r.md', {'name': 'big.zip', 'bytes': 300 << 20})
        self.assertIn('The scene, big.zip (300.0 MB), is too large to attach: its link: ', body)

    def test_the_address_stays_short(self):
        body = er.email_body('x' * 5000, [('Row %d' % k, 'y' * 80) for k in range(60)], 'r.md')
        self.assertLessEqual(len(er.mailto('subject', body)), er.MAILTO_MOST)


class SceneForSending(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix='report-scene-test-'))
        self.addCleanup(shutil.rmtree, str(self.folder), True)

    def staged(self):
        texture = self.folder / 'textures/wood.tx'
        texture.parent.mkdir(parents=True)
        texture.write_bytes(b'wood')
        gone = (self.folder / 'textures/gone.png').as_posix()
        staged = rp.Staged('rdla')
        self.addCleanup(staged.discard)
        staged.add('scene', '\n'.join(['ImageMap("/a") { ["texture"] = %s, }' % rdla.string(str(texture)),
                                       'ImageMap("/b") { ["texture"] = %s, }' % rdla.string(gone),
                                       'RenderOutput("/o") { ["file_name"] = %s, }' % rdla.string('output/beauty.exr')]))
        return staged, texture, gone

    def strings(self, package):
        scene = (package / 'scene.rdla').read_text(encoding='utf-8')
        return scene, [rp.unescape(m.group(1)) for m in rp.STRING.finditer(scene)]

    def test_textures_left_out_and_nothing_of_the_machine_left(self):
        staged, texture, gone = self.staged()
        package = rp.pack(staged, rp.check(staged), self.folder / 'package', None, False, 'auto', {}, '9.9',
                          leave_out=('Textures',), blank_missing=True)
        scene, values = self.strings(package)
        self.assertNotIn(self.folder.as_posix(), scene)
        self.assertNotIn(str(self.folder), scene)
        self.assertEqual(values.count(''), 2)  # the texture left out and the one not found
        self.assertFalse((package / 'assets').exists() and any((package / 'assets').rglob('*.tx')))
        manifest = json.loads((package / 'manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(manifest['left_out'], [{'file': 'wood.tx', 'kind': 'Textures', 'bytes': 4}])
        self.assertEqual(manifest['missing'], ['gone.png'])
        self.assertIn('Left out (the scenes name them by an empty path): 1 textures', (package / 'README.txt').read_text(encoding='utf-8'))

    def test_with_textures_they_are_packed(self):
        staged, texture, gone = self.staged()
        package = rp.pack(staged, rp.check(staged), self.folder / 'package', None, False, 'auto', {}, '9.9', blank_missing=True)
        scene, values = self.strings(package)
        self.assertNotIn(self.folder.as_posix(), scene)
        self.assertTrue(any(v.startswith('assets/') and v.endswith('wood.tx') for v in values))
        self.assertEqual(values.count(''), 1)

    def test_package_for_render_itself_is_unchanged(self):
        staged, texture, gone = self.staged()
        package = rp.pack(staged, rp.check(staged), self.folder / 'package', None, False, 'auto', {}, '9.9')
        scene, values = self.strings(package)
        self.assertIn(gone, values)  # a file not found stays named, as before
        self.assertEqual(json.loads((package / 'manifest.json').read_text(encoding='utf-8'))['missing'], [gone])


class Window(unittest.TestCase):
    SOURCE = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/engine_report.py').read_text(encoding='utf-8')

    def test_the_window_offers_them(self):
        self.assertIn("('Email Report...', email,", self.SOURCE)
        self.assertIn("QtWidgets.QPushButton('Package the Scene...')", self.SOURCE)
        self.assertIn("QtWidgets.QCheckBox('With its textures')", self.SOURCE)
        self.assertIn("scene_rows = [(label, redact(value)) for label, value in scene_summary()]", self.SOURCE)

    def test_the_package_keeps_no_path_and_says_no_name(self):
        body = self.SOURCE[self.SOURCE.index('def package_scene('):]
        body = body[:body.index('\ndef ')]
        self.assertIn("blank_missing=True", body)
        self.assertIn("held.write_bytes(redact(held.read_bytes().decode('utf-8')).encode('utf-8'))", body)
        self.assertIn("render_package.pack(staged, checked, folder, runtime, False,", body)  # no runtime in it


if __name__ == '__main__':
    unittest.main()

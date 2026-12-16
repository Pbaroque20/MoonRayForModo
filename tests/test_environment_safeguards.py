# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Safeguards for a tester's lost environment (2026-12-15: "MoonRay stopped using the Environment light ... No error
messages nothing", MoonRay and MoonLightIPR alike, for every scene after a larger one in that Modo, until a restart):
the environment's texture checked before MoonRay is given it, made again, else lit by its average colour; the renderers
kept loaded started fresh for another scene; each said in the Render Log."""
import ast
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for name in ('lx', 'lxu', 'lxu.command', 'lxu.select', 'lxifc', 'modo'):
    sys.modules.setdefault(name, types.ModuleType(name))
from moonray_modo import environments  # noqa: E402

PANEL = ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py'
RENDER = ROOT / 'kit/MoonRayForModo/python/moonray_modo/render.py'


class Usable(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        environments.take_events()

    def write(self, name, data):
        path = self.folder / name
        path.write_bytes(data)
        return str(path)

    def test_textures_by_their_first_bytes(self):
        self.assertTrue(environments.usable(self.write('a.tx', b'II*\x00' + b'\0' * 200)))
        self.assertTrue(environments.usable(self.write('a.exr', b'\x76\x2f\x31\x01' + b'\0' * 200)))
        self.assertTrue(environments.usable(self.write('a.pfm', b'PF\n512 256\n-1.0\n' + b'\0' * 200)))
        self.assertFalse(environments.usable(self.write('empty.tx', b'')))
        self.assertFalse(environments.usable(self.write('junk.tx', b'<html>' + b'\0' * 200)))
        self.assertFalse(environments.usable(str(self.folder / 'missing.tx')))
        self.assertTrue(environments.usable(str(self.folder / 'tile.<UDIM>.tx')))

    def test_made_again_where_it_cannot_be_read(self):
        good = self.write('good.tx', b'II*\x00' + b'\0' * 200)
        made = [self.write('bad.tx', b''), good]
        path = environments._guarded(lambda: made.pop(0), {'name': 'Environment'}, 'gradient')
        self.assertEqual(path, good)
        events = environments.take_events()
        self.assertEqual(len(events), 1)
        self.assertIn('could not be read; it was made again', events[0])

    def test_lit_by_its_average_where_it_never_can(self):
        bad = self.write('bad.tx', b'')
        self.assertIsNone(environments._guarded(lambda: bad, {'name': 'Environment'}, 'gradient'))
        self.assertIn('average colour', environments.take_events()[-1])
        grey = environments._average({'kind': 'grad4', 'zenith': [0.9] * 3, 'sky': [0.34] * 3, 'ground': [0.34] * 3,
                                      'nadir': [0.03] * 3, 'sky_exponent': 4.0, 'ground_exponent': 4.0})
        self.assertTrue(0.03 < grey[0] < 0.9)
        self.assertEqual(environments._average({'kind': 'image', 'path': 'x'}), [0.5, 0.5, 0.5])

    def test_a_good_texture_says_nothing(self):
        good = self.write('good.tx', b'II*\x00' + b'\0' * 200)
        self.assertEqual(environments._guarded(lambda: good, {'name': 'Environment'}, 'gradient'), good)
        self.assertEqual(environments.take_events(), [])


def method(path, name):
    text = path.read_text(encoding='utf-8')
    node = next(n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.FunctionDef) and n.name == name)
    namespace = {}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), namespace)
    return namespace[name], ast.get_source_segment(text, node)


class FreshEnginesForAnotherScene(unittest.TestCase):
    def panel(self, key, running=True):
        notes, released = [], []
        session = SimpleNamespace(running=lambda: running)
        renderer = SimpleNamespace(session=session, moonlightipr=SimpleNamespace(running=lambda: False),
                                   output_busy=lambda: False, release_engines=lambda: released.append(1),
                                   kit_note=notes.append)
        panel = SimpleNamespace(renderer=renderer, _scene_key=lambda: key[0])
        return panel, notes, released

    def test_released_for_another_scene_and_said(self):
        fresh, _ = method(PANEL, '_fresh_engines_for_scene')
        key = [('kitchen', 'C:/k.lxo', 'polyRender001')]
        panel, notes, released = self.panel(key)
        fresh(panel)                                           # the first scene: nothing to compare with
        fresh(panel)                                           # the same scene again
        self.assertEqual(released, [])
        key[0] = ('Untitled2', '', 'polyRender001')            # a new scene, the kitchen left open
        fresh(panel)
        self.assertEqual(released, [1])
        self.assertIn('started fresh', notes[0])
        self.assertIn('Untitled2', notes[0])

    def test_nothing_loaded_nothing_said(self):
        fresh, _ = method(PANEL, '_fresh_engines_for_scene')
        key = [('a', '', 'r')]
        panel, notes, released = self.panel(key, running=False)
        fresh(panel)
        key[0] = ('b', '', 'r')
        fresh(panel)
        self.assertEqual((released, notes), ([], []))

    def test_asked_before_every_render(self):
        _, source = method(PANEL, '_submit')
        self.assertLess(source.index('self._fresh_engines_for_scene()'), source.index('self.renderer.submit(scene, self.runtime_path()'))


class RenderLog(unittest.TestCase):
    def test_notes_kept_for_the_next_renders_log(self):
        note, _ = method(RENDER, 'kit_note')
        held, source = method(RENDER, '_held_notes')
        renderer = SimpleNamespace(log='')
        terminal = types.ModuleType('moonray_modo.terminal')
        terminal.note = lambda source, text: None
        kept = sys.modules.get('moonray_modo.terminal')
        sys.modules['moonray_modo.terminal'] = terminal
        try:
            note.__globals__['__package__'] = 'moonray_modo'
            held.__globals__['__package__'] = 'moonray_modo'
            note(renderer, 'Safeguard: something')
            self.assertIn('MoonRay for Modo: Safeguard: something', renderer.log)
            environments._event('Safeguard: the environment')
            begun = held(renderer)
            self.assertIn('Safeguard: something', begun)
            self.assertIn('Safeguard: the environment', begun)
            self.assertEqual(held(renderer), '')
        finally:
            if kept is not None:
                sys.modules['moonray_modo.terminal'] = kept
        render_text = RENDER.read_text(encoding='utf-8')
        self.assertEqual(render_text.count('self._held_notes()'), 2)

    def test_notes_kept_as_the_log_is_trimmed(self):
        # XPU2 writes 64 KB of the log in seconds: a note at its top was gone before the render ended.
        note, _ = method(RENDER, 'kit_note')
        logged, _ = method(RENDER, '_logged')
        terminal = types.ModuleType('moonray_modo.terminal')
        terminal.note = lambda source, text: None
        kept = sys.modules.get('moonray_modo.terminal')
        sys.modules['moonray_modo.terminal'] = terminal
        try:
            note.__globals__['__package__'] = 'moonray_modo'
            renderer = SimpleNamespace(log='')
            logged(renderer, 'first words\n')
            note(renderer, 'Safeguard: kept')
            for _ in range(200):
                logged(renderer, 'x' * 1000 + '\n')
            self.assertTrue(renderer.log.startswith('MoonRay for Modo: Safeguard: kept\n'))
            self.assertLessEqual(len(renderer.log), 65536 + 100)
            renderer.log = 'reset by a new render\n'
            note(renderer, 'Safeguard: again')
            self.assertIn('reset by a new render', renderer.log)
        finally:
            if kept is not None:
                sys.modules['moonray_modo.terminal'] = kept
        self.assertIn('self._logged(text)', RENDER.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The first step of a pull, which the hand waits for: the kit works nothing out for it that it knows, or that only the release needs (rhea/DESIGN.md 75). Before
2027-01-01 it held Modo 25 to 38 ms on the user's Cobra, where the steps after it took 5, and 115 at a session's first pull."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
sys.path.insert(0, str(PACKAGE.parent))
sys.path.insert(0, str(ROOT / 'tests'))
from moonray_modo import native  # noqa: E402
from test_bucket_settings import persistent_session  # noqa: E402
from test_edits_at_once import _function  # noqa: E402

PANEL = (PACKAGE / 'panel.py').read_text(encoding='utf-8')
RENDER = (PACKAGE / 'render.py').read_text(encoding='utf-8')


class Settings(unittest.TestCase):
    """The scene's settings, asked for ten times over as a step is submitted."""

    def panel(self, asked):
        stored = {'denoising': {'engine': 'optix'}}
        names = dict(properties=SimpleNamespace(scene_settings=lambda: asked.append('stored') or stored),
                     scene_settings=SimpleNamespace(complete=lambda values, copied=True: asked.append('complete') or dict(values, samples=4)))
        held = SimpleNamespace(buffer=SimpleNamespace(currentData=lambda: 'beauty'))
        held._settings_values_stored = lambda: _function('panel.py', '_settings_values_stored', **names)(held)
        values = _function('panel.py', '_settings_values', **names)
        held.values = lambda: values(held)
        return held

    def test_read_once_for_a_step(self):
        asked = []
        held = self.panel(asked)
        held._settings_once = {}
        first = held.values()
        first['denoising'] = None           # (what one of those who ask does with its own is nothing to the next)
        for _ in range(4):
            self.assertEqual(held.values(), {'denoising': {'engine': 'optix'}, 'samples': 4, 'preview_buffer': 'beauty'})
            self.assertEqual(held._settings_values_stored(), {'denoising': {'engine': 'optix'}})
        self.assertEqual(asked, ['stored', 'complete'])
        # The buffer looked at may be another meanwhile (_limit_buffers).
        held.buffer = SimpleNamespace(currentData=lambda: 'alpha')
        self.assertEqual(held.values()['preview_buffer'], 'alpha')

    def test_and_every_time_else(self):
        asked = []
        held = self.panel(asked)
        for once in ('none', None):
            if once is None:
                held._settings_once = None
            held.values(), held.values()
        self.assertEqual(asked, ['stored', 'complete'] * 4)

    def test_only_while_a_step_of_a_drag_is_submitted(self):
        """And not kept past it, whatever becomes of it."""
        at = PANEL.index('    def _submit(self, scene, output=None, refining=False, digest=None):')
        begins = PANEL[at:PANEL.index("        self._step_before=None      # (what a drag's step goes on from: _step_on)", at)]
        source = begins + '        return went(self,scene)\n'
        seen = []

        def went(held, scene):
            seen.append((scene, held.__dict__.get('_settings_once')))
            if scene.get('fails'):
                raise ValueError('as any does')
            return 'sent'
        names = {'went': went, 'DRAG_MARKS': ('_drag', '_xpu2_drag')}
        import textwrap
        exec(compile(textwrap.dedent(source), 'panel', 'exec'), names)
        held = SimpleNamespace()
        held._submit = lambda *a: names['_submit'](held, *a)
        self.assertEqual(held._submit({'_xpu2_drag': True}), 'sent')
        self.assertEqual(seen.pop(), ({'_xpu2_drag': True}, {}))
        self.assertIsNone(held._settings_once)
        with self.assertRaises(ValueError):
            held._submit({'_drag': True, 'fails': 1})
        self.assertIsNone(held._settings_once)
        seen.clear()
        held._submit({'meshes': []})
        self.assertEqual(seen, [({'meshes': []}, None)])


class Session(unittest.TestCase):
    """Whether the session is to be started again for a preference that changed: looked at with the scene that is sent once the mouse is let go."""

    def sent(self, drag, switches=('as before',), running=True):
        Session = persistent_session()
        held = Session.__new__(Session)
        said = []
        held.__dict__.update(closed=False, stopping=False, root=None, idle=SimpleNamespace(cancel=lambda: None), latest=None, sent=None, applied=None, xpu2_active=True,
                             signature=('runtime', 4, 'auto', 0, None, 'as before', True), xpu2_isa='avx', running=lambda: running, process=SimpleNamespace(kill=lambda: said.append('started again')),
                             _dispatch=lambda: said.append('sent'), _launch=lambda: said.append('launched'))
        where = sys.modules[Session.__module__] if Session.__module__ in sys.modules else None
        names = Session.submit.__globals__
        asked = []
        with mock.patch.dict(names, {'say_choices': lambda *a: None, 'write_region': lambda *a: None, 'vintage_optics': lambda text: False, 'xpu2_chosen': lambda session: True,
                                     'native': SimpleNamespace(source_switches=lambda: asked.append(1) or switches, cpu_instruction_set=lambda: 'avx')}):
            held.submit('text', Path('runtime'), 4, 'auto', 7, drag=drag)
        del where
        return said, len(asked)

    def test_a_step_is_sent_without_a_look(self):
        self.assertEqual(self.sent(True, ('another',)), (['sent'], 0))

    def test_any_other_scene_is_held_against_what_the_session_was_started_with(self):
        self.assertEqual(self.sent(False), (['sent'], 1))
        self.assertEqual(self.sent(False, ('another',)), (['started again'], 1))

    def test_one_that_has_ended_is_started_as_ever(self):
        self.assertEqual(self.sent(True, running=False), (['launched'], 1))


class Process(unittest.TestCase):
    def test_a_step_leaves_the_other_process_as_it_was(self):
        """That renders what the session does not, or makes something of a finished picture: neither is there in a pull. Its environment took 2 ms."""
        ready = RENDER[RENDER.index('    def _pass_ready('):RENDER.index('    def _xpu2_fallback(')]
        guard = "            if not (self.using_session and snapshot.get('_xpu2_drag')):\n"
        self.assertEqual(ready.count(guard), 1)
        inside = ready[ready.index(guard) + len(guard):ready.index('            self.engine_mode=mode\n')]
        self.assertTrue(all(line.startswith('                ') for line in inside.splitlines()), inside)
        self.assertIn('self.process.setProcessEnvironment(env)', inside)
        # The size of the buckets is the session's too.
        self.assertLess(ready.index("bucket_size=options.render_values("), ready.index(guard))


class Preferences(unittest.TestCase):
    def test_nothing_is_imported_to_read_one(self):
        """Through PySide's hook an import takes longer than the reading: ninety of them in one look."""
        import ast
        tree = ast.parse((PACKAGE / 'native.py').read_text(encoding='utf-8'))
        for name in ('settings_name', '_switch', '_setting'):
            node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)
            self.assertFalse([n for n in ast.walk(node) if isinstance(n, (ast.Import, ast.ImportFrom))], name)

    def test_with_qt_and_without(self):
        core = SimpleNamespace(QSettings=lambda *a: SimpleNamespace(value=lambda key, default: {'booleans': 'false'}.get(key, default)))
        with mock.patch.dict(sys.modules, {'PySide2': SimpleNamespace(QtCore=core)}), mock.patch.object(native, '_store_stamp', lambda *a: None):
            native.settings_forget()
            self.assertTrue(native._qt_there())
            self.assertFalse(native._switch('booleans', 'MOONRAY_MODO_BOOLEANS'))
            self.assertEqual(native._setting('nothing of it', 'its default'), 'its default')
        native.settings_forget()
        with mock.patch.dict(sys.modules, {'PySide2': None}), mock.patch.dict('os.environ', {'MOONRAY_MODO_BOOLEANS': '0'}):
            self.assertFalse(native._qt_there())
            self.assertFalse(native._switch('booleans', 'MOONRAY_MODO_BOOLEANS'))
            self.assertTrue(native._switch('rainbow', 'MOONRAY_MODO_RAINBOW_THAT_IS_NOT_SET'))
            self.assertEqual(native._setting('booleans', 'its default'), 'its default')


if __name__ == '__main__':
    unittest.main()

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
# Modo's modules stood in for while the kit's are imported, then taken away again: left in place, other tests found a
# stand-in lxu without its utils.
_STOOD = [name for name in ('lx', 'lxu', 'lxu.command', 'lxu.select', 'lxifc', 'modo') if name not in sys.modules]
for name in _STOOD:
    sys.modules[name] = types.ModuleType(name)
from moonray_modo import environments, environment_diagnosis, entities  # noqa: E402,F401
for name in _STOOD:
    sys.modules.pop(name, None)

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


class StaleCaches(unittest.TestCase):
    """What one reading holds (channel values by item identity, the Shader Tree's order), found still held as the next
    begins: Modo gives every scene's items the same identities, so it read later scenes with an earlier one's values."""

    def setUp(self):
        self.host = types.ModuleType('moonray_modo.host')
        self.host.held_channels = type('held_channels', (), {'_depth': 0})
        self.host._CHANNELS = None
        self.layers = types.ModuleType('moonray_modo.layers')
        self.layers._DEPTH, self.layers._HELD = 0, None
        import moonray_modo
        self.package = moonray_modo
        self.kept = {n: sys.modules.get('moonray_modo.' + n) for n in ('host', 'layers')}
        self.kept_attributes = {n: getattr(moonray_modo, n, None) for n in ('host', 'layers')}
        for n, module in (('host', self.host), ('layers', self.layers)):
            sys.modules['moonray_modo.' + n] = module
            setattr(moonray_modo, n, module)
        self.d = environment_diagnosis
        self.d._SAID.clear()
        self.d.READINGS[0] = self.d.MOVES[0] = 0
        environments.take_events()

    def tearDown(self):
        for n, m in self.kept.items():
            if m is None:
                sys.modules.pop('moonray_modo.' + n, None)
            else:
                sys.modules['moonray_modo.' + n] = m
            if self.kept_attributes[n] is None:
                if hasattr(self.package, n):
                    delattr(self.package, n)
            else:
                setattr(self.package, n, self.kept_attributes[n])

    def test_none_held_nothing_said(self):
        self.assertEqual(self.d.stale_caches(), [])
        self.assertEqual(environments.take_events(), [])

    def test_held_ones_said_and_let_go(self):
        self.host.held_channels._depth, self.host._CHANNELS = 1, {('environment016', 'radiance'): 0.0}
        self.layers._DEPTH, self.layers._HELD = 1, {('ordered', 'polyRender010'): []}
        found = self.d.stale_caches()
        self.assertEqual(len(found), 2)
        self.assertEqual((self.host.held_channels._depth, self.host._CHANNELS, self.layers._DEPTH, self.layers._HELD), (0, None, 0, None))
        self.assertIn('still held', environments.take_events()[0])

    def test_not_while_a_reading_or_a_move_holds_them(self):
        self.host.held_channels._depth, self.host._CHANNELS = 1, {}
        for counter in (self.d.READINGS, self.d.MOVES):
            counter[0] = 1
            self.assertEqual(self.d.stale_caches(), [])
            counter[0] = 0
        self.assertEqual(self.host.held_channels._depth, 1)

    def test_the_reading_asks_first_and_explains_after(self):
        text = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/host.py').read_text(encoding='utf-8')
        body = text[text.index('def snapshot('):text.index('def _snapshot(')]
        self.assertLess(body.index('diagnosis.stale_caches()'), body.index('with held_tree(), held_channels():'))
        self.assertIn('diagnosis.explain(modo.Scene(),result)', body)
        self.assertIn('held_channels._depth = max(0, held_channels._depth - 1)', text)


class ReplacingEnvLight(unittest.TestCase):
    def scene(self, texture):
        return {'entities': [{'class': 'EnvLight', 'name': 'dwEnvLight', 'identity': 'domeLight001',
                              'parameters': {'modo_replace_environment': True, 'texture': texture}}]}

    def test_a_missing_picture_does_not_replace_modos_environment(self):
        from moonray_modo import entities
        environments.take_events()
        self.assertFalse(entities.replaces_environment(self.scene(r'C:\nowhere\gone.exr')))
        self.assertIn("Modo's environment is kept", environments.take_events()[-1])

    def test_a_picture_there_or_none_replaces_it(self):
        from moonray_modo import entities
        folder = Path(tempfile.mkdtemp())
        there = folder / 'sky.exr'
        there.write_bytes(b'\x76\x2f\x31\x01' + b'\0' * 100)
        self.assertTrue(entities.replaces_environment(self.scene(str(there))))
        self.assertTrue(entities.replaces_environment(self.scene('')))


class ModoDomeLight(unittest.TestCase):
    def test_an_environment_of_its_colour_and_strength(self):
        dome, _ = method(ROOT / 'kit/MoonRayForModo/python/moonray_modo/host.py', 'dome_light')
        channels = {'radiance': 2.5, 'visCam': 0, 'visInd': 1, 'visRefl': 1, 'visRefr': 1, 'enable': 1}
        dome.__globals__['channel'] = lambda item, name, default=None: channels.get(name, default)
        dome.__globals__['color'] = lambda item, prefix, default=(1, 1, 1): [0.2, 0.4, 0.8]
        layers = types.ModuleType('moonray_modo.layers')
        layers.ordered_items = lambda item: []                     # no pictures on it
        kept = sys.modules.get('moonray_modo.layers')
        sys.modules['moonray_modo.layers'] = layers
        self.addCleanup(lambda: sys.modules.__setitem__('moonray_modo.layers', kept) if kept is not None
                        else sys.modules.pop('moonray_modo.layers', None))
        dome.__globals__['__package__'] = 'moonray_modo'
        material = SimpleNamespace(type='lightMaterial', children=lambda: [])
        item = SimpleNamespace(id='domeLight001', name='Dome Light', children=lambda: [material])
        warnings = []
        env = dome(item, warnings)
        self.assertEqual((env['kind'], env['zenith'], env['intensity'], env['camera']), ('constant', [0.2, 0.4, 0.8], 2.5, False))
        self.assertEqual(warnings, [])
        channels['radiance'] = 0.0
        self.assertIsNone(dome(item, warnings))      # no strength: left out, as an environment of none is
        channels['radiance'], channels['enable'] = 2.5, 0
        self.assertIsNone(dome(item, warnings))

    def test_its_pictures_read_as_an_environments(self):
        text = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/host.py').read_text(encoding='utf-8')
        body = text[text.index('def dome_light('):text.index('def render_visible(')]
        self.assertIn("channel(layer, 'effect', '') in ('lightColor', 'envColor')", body)
        self.assertIn('read_environment(modo.Scene(), item, warnings, children=pictures)', body)
        env = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/environments.py').read_text(encoding='utf-8')
        self.assertIn("if effect=='lightColor':effect='envColor'", env)
        self.assertIn('stop_type=environment.type', env)
        self.assertIn('result.extend(read_environment(scene, environment, warnings, lights, read))', env)

    def test_read_with_the_environments(self):
        text = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/host.py').read_text(encoding='utf-8')
        self.assertIn("if item.type == 'domeLight':", text)
        self.assertIn("collect_environments(scene, warnings) + [d for d in dome_lights if d]", text)

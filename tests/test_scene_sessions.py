# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Sessions never overlap, and a scene change ends them (the user, 2026-12-22: "we're going to need to make sessions
not overlap. if the user changes scenes, any session process should get killed", "this is to mitigate gpu issues",
"if a scene is different but shares the same name, the scene loaded in the session should have a unique identifier").

scene_watch.identity tells each scene from every other this Modo has had: two new scenes share their render item
(polyRender010) and in turn a name, and a closed scene's address may be given the next one. The renderer looks at it
twice a second while a process of its runs, and before each render: another scene current, every process is killed at
once, said in one line of the Render Log and nothing on the status line ("keep the status session indications silent,
it's too verbose"), and told the window. Neither of its sessions starts while the other is still running.
tools/probe_cl_scene_switch.py looked at what Modo says as scenes change; tools/probe_gui_scene_sessions.py checks it in
a test Modo."""
import ast
import importlib
import pathlib
import sys
import types
import unittest
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
sys.path.insert(0, str(PACKAGE.parent))
RENDER = PACKAGE / 'render.py'
PANEL = PACKAGE / 'panel.py'
PERSISTENT = PACKAGE / 'persistent.py'
MOONLIGHTIPR = PACKAGE / 'moonlightipr_session.py'


def method(path, name, **names):
    """One function of a module, compiled alone, with names standing in for the module's own."""
    text = path.read_text(encoding='utf-8')
    node = next(n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.FunctionDef) and n.name == name)
    namespace = dict(names)
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), namespace)
    return namespace[name], ast.get_source_segment(text, node)


class _Scene:
    def __init__(self, address):
        self.address = address

    def __peekobj__(self):
        return self.address


class Identity(unittest.TestCase):
    def setUp(self):
        self.saved = {name: sys.modules.get(name) for name in ('lx', 'lxifc', 'modo', 'moonray_modo.scene_watch')}
        lx = types.ModuleType('lx')
        lx.object = SimpleNamespace(Scene=lambda scene: scene)
        lxifc = types.ModuleType('lxifc')
        lxifc.SceneItemListener = object
        self.open = SimpleNamespace(scene=_Scene(100), name='Untitled')
        modo = types.ModuleType('modo')
        modo.Scene = lambda: self.open
        sys.modules.update(lx=lx, lxifc=lxifc, modo=modo)
        sys.modules.pop('moonray_modo.scene_watch', None)
        import moonray_modo
        # The package's own name for the module is taken back too: left, a later "from moonray_modo import scene_watch"
        # found this one, with its stand-in lx.
        self.package, self.attribute = moonray_modo, moonray_modo.__dict__.get('scene_watch')
        # (Imported by its name: a from-import gives the package's own where another test left one.)
        self.watch = scene_watch = importlib.import_module('moonray_modo.scene_watch')
        scene_watch._held.update(listener=object(), com=object())     # no Modo to add a listener to

    def tearDown(self):
        for name, module in self.saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
        if self.attribute is None:
            self.package.__dict__.pop('scene_watch', None)
        else:
            self.package.scene_watch = self.attribute

    def test_the_same_scene_keeps_its_identity(self):
        first = self.watch.identity()
        self.assertIsNotNone(first)
        self.assertEqual(self.watch.identity(), first)
        self.assertEqual(self.watch.identity(_Scene(100)), first)

    def test_two_scenes_of_one_name_are_told_apart(self):
        kitchen = self.watch.current()
        self.open = SimpleNamespace(scene=_Scene(200), name='Untitled')
        other = self.watch.current()
        self.assertEqual((kitchen[1], other[1]), ('Untitled', 'Untitled'))
        self.assertNotEqual(kitchen[0], other[0])

    def test_a_scene_made_where_one_was_closed_is_another(self):
        closed = self.watch.identity(_Scene(300))
        self.watch._Listener().sil_SceneDestroy(_Scene(300))
        self.assertNotEqual(self.watch.identity(_Scene(300)), closed)

    def test_told_of_a_scene_made_at_an_address_held(self):
        held = self.watch.identity(_Scene(400))
        self.watch._Listener().sil_SceneCreate(_Scene(400))
        self.assertNotEqual(self.watch.identity(_Scene(400)), held)

    def test_switching_back_finds_the_same_identity(self):
        first = self.watch.identity(_Scene(500))
        second = self.watch.identity(_Scene(600))
        self.assertEqual(self.watch.identity(_Scene(500)), first)
        self.assertNotEqual(first, second)

    def test_a_scene_that_cannot_be_read(self):
        def broken():
            raise RuntimeError('no scene')
        sys.modules['modo'].Scene = broken
        self.assertIsNone(self.watch.identity())
        self.assertEqual(self.watch.current(), (None, ''))


class SceneSwitched(unittest.TestCase):
    def renderer(self, running=('MoonRay XPU2',), output=False, elsewhere=False):
        self.notes, self.ended, self.left, self.said = [], [], [], []
        self.output, self.elsewhere = output, elsewhere
        return SimpleNamespace(scene=None, scene_name='', output_busy=lambda: self.output,
                               output_elsewhere=lambda: self.elsewhere,
                               end_all=lambda: self.ended.append(1) or list(running), kit_note=self.notes.append,
                               status=SimpleNamespace(emit=self.said.append),
                               scene_left=SimpleNamespace(emit=self.left.append))

    def test_another_scene_ends_every_process_in_one_line_of_the_log(self):
        switched, _ = method(RENDER, '_scene_switched')
        renderer = self.renderer()
        switched(renderer, 1, 'kitchen')                       # the first scene: nothing to compare with
        switched(renderer, 1, 'kitchen')                       # the same one again
        self.assertEqual(self.ended, [])
        switched(renderer, 2, 'Untitled')
        self.assertEqual(self.ended, [1])
        self.assertEqual(self.notes, ['Safeguard: another scene is current (Untitled, after kitchen): MoonRay XPU2 ended.'])
        self.assertEqual(self.left, ['MoonRay XPU2'])
        self.assertEqual(self.said, [])                        # the status line says nothing of it
        self.assertEqual(renderer.scene, 2)

    def test_two_scenes_of_one_name(self):
        switched, _ = method(RENDER, '_scene_switched')
        renderer = self.renderer()
        switched(renderer, 1, 'Untitled')
        switched(renderer, 2, 'Untitled')
        self.assertEqual(self.ended, [1])

    def test_nothing_running_nothing_said(self):
        switched, _ = method(RENDER, '_scene_switched')
        renderer = self.renderer(running=())
        switched(renderer, 1, 'a')
        switched(renderer, 2, 'b')
        self.assertEqual((self.notes, self.left), ([], []))
        self.assertEqual(renderer.scene, 2)

    def test_a_render_to_files_goes_on(self):
        for busy in ('output', 'elsewhere'):
            with self.subTest(busy=busy):
                switched, _ = method(RENDER, '_scene_switched')
                renderer = self.renderer(**{busy: True})
                switched(renderer, 1, 'kitchen')
                switched(renderer, 2, 'garden')
                self.assertEqual(self.ended, [])
                self.assertEqual(renderer.scene, 1)            # looked at again once it is done
                setattr(self, busy, False)
                switched(renderer, 2, 'garden')
                self.assertEqual(self.ended, [1])

    def test_a_scene_that_cannot_be_read_changes_nothing(self):
        switched, _ = method(RENDER, '_scene_switched')
        renderer = self.renderer()
        switched(renderer, 1, 'kitchen')
        switched(renderer, None, '')
        self.assertEqual((self.ended, renderer.scene), ([], 1))

    def test_looked_at_before_every_render(self):
        _, source = method(RENDER, 'submit')
        self.assertLess(source.index('self._scene_switched(*scene_watch.current())'), source.index('self.pending = request'))

    def test_looked_at_while_a_process_runs(self):
        _, source = method(RENDER, '_look_at_scene')
        self.assertIn('if self.closed or not self.running_processes():return', source)
        self.assertIn('if command_running():return', source)
        self.assertIn('self._scene_switched(*scene_watch.current())', source)


class EndAll(unittest.TestCase):
    def renderer(self, session=False, moonlightipr=False, own=False, rendering=False):
        calls = []
        renderer = SimpleNamespace(stop=lambda quiet=False: calls.append(('stop', quiet)),
                                   moonlightipr=SimpleNamespace(end_now=lambda: calls.append('end moonlightipr')),
                                   live_filters=SimpleNamespace(end=lambda: calls.append('end filters')),
                                   buffers=SimpleNamespace(compositor=SimpleNamespace(end=lambda: calls.append('end composite'))),
                                   pending=None, progress_timer=SimpleNamespace(isActive=lambda: rendering))
        qt = SimpleNamespace(QProcess=SimpleNamespace(NotRunning=0))
        running, _ = method(RENDER, 'running_processes', QtCore=qt)
        renderer.session = SimpleNamespace(running=lambda: session, engine_name=lambda: 'MoonRay XPU2',
                                           stop=lambda: calls.append('session stop'))
        renderer.moonlightipr.running = lambda: moonlightipr
        renderer.process = SimpleNamespace(state=lambda: 2 if own else 0)
        renderer.running_processes = lambda: running(renderer)
        end_all, _ = method(RENDER, 'end_all', QtCore=qt)
        return renderer, calls, end_all

    def test_a_render_under_way_is_stopped_quietly(self):
        renderer, calls, end_all = self.renderer(session=True, moonlightipr=True, own=True)
        self.assertEqual(end_all(renderer), ['MoonRay XPU2', 'MoonLightIPR', 'MoonRay'])
        # And the display filters' program and the compositor's with them (live_filters, live_composite), first: they hold
        # the last scene's pictures.
        self.assertEqual(calls, ['end filters', 'end composite', ('stop', True), 'end moonlightipr'])

    def test_one_kept_loaded_and_idle_is_simply_ended(self):
        renderer, calls, end_all = self.renderer(session=True)
        self.assertEqual(end_all(renderer), ['MoonRay XPU2'])
        self.assertEqual(calls, ['end filters', 'end composite', 'session stop', 'end moonlightipr'])

    def test_nothing_running_is_left_alone(self):
        renderer, calls, end_all = self.renderer(rendering=True)
        self.assertEqual(end_all(renderer), [])
        self.assertEqual(calls, ['end filters', 'end composite'])

    def test_a_quiet_stop_says_nothing(self):
        _, source = method(RENDER, 'stop')
        self.assertIn("if not quiet:self.status.emit('Stopped')", source)

    def test_a_closed_scene_ends_them_at_once(self):
        _, source = method(PANEL, '_scene_closed')
        self.assertIn('self.renderer.end_all()', source)
        self.assertNotIn('release_engines', PANEL.read_text(encoding='utf-8'))


class OneAtATime(unittest.TestCase):
    def setUp(self):
        self.now = [100.0]
        self.clear, _ = method(RENDER, '_clear_to_start', time=SimpleNamespace(monotonic=lambda: self.now[0]),
                               WAIT_FOR_END=10.0)
        self.notes, self.ends = [], []
        self.running = {'session': False, 'moonlightipr': False}

        def session(name):
            return SimpleNamespace(running=lambda: self.running[name], end_now=lambda: self.ends.append(name),
                                   engine_name=lambda: 'MoonRay XPU2')
        self.renderer = SimpleNamespace(session=session('session'), moonlightipr=session('moonlightipr'),
                                        _start_waits={}, kit_note=self.notes.append)

    def test_starts_at_once_with_nothing_else_running(self):
        self.assertTrue(self.clear(self.renderer, self.renderer.session))
        self.assertEqual(self.ends, [])

    def test_waits_for_the_other_to_be_gone(self):
        self.running['moonlightipr'] = True                    # told to quit, still on the card
        self.assertFalse(self.clear(self.renderer, self.renderer.session))
        self.assertEqual(self.ends, ['moonlightipr'])          # ended outright
        self.now[0] += 0.5
        self.assertFalse(self.clear(self.renderer, self.renderer.session))
        self.running['moonlightipr'] = False
        self.assertTrue(self.clear(self.renderer, self.renderer.session))
        self.assertEqual(self.renderer._start_waits, {})
        self.assertEqual(self.notes, [])

    def test_its_own_process_does_not_hold_it_back(self):
        self.running['session'] = True
        self.assertTrue(self.clear(self.renderer, self.renderer.session))

    def test_starts_all_the_same_after_the_wait_and_says_so(self):
        self.running['session'] = True
        self.assertFalse(self.clear(self.renderer, self.renderer.moonlightipr))
        self.now[0] += 10.5
        self.assertTrue(self.clear(self.renderer, self.renderer.moonlightipr))
        self.assertIn('MoonRay XPU2 still ran 10 s', self.notes[0])

    def test_both_sessions_are_told(self):
        source = RENDER.read_text(encoding='utf-8')
        self.assertIn('self.session.clear_to_start=lambda:self._clear_to_start(self.session)', source)
        self.assertIn('self.moonlightipr.clear_to_start=lambda:self._clear_to_start(self.moonlightipr)', source)


class Launches(unittest.TestCase):
    def state(self, clear):
        self.later = []
        return SimpleNamespace(latest={'id': 1}, closed=False, running=lambda: False, clear_to_start=lambda: clear,
                               _launch_later=lambda: self.later.append(1))

    def test_a_session_waits_its_turn(self):
        for path in (PERSISTENT, MOONLIGHTIPR):
            with self.subTest(path=path.name):
                launch, _ = method(path, '_launch')
                state = self.state(False)
                launch(state)                                  # returns before anything is started
                self.assertEqual(self.later, [1])

    def test_a_running_moonlightipr_is_not_started_again(self):
        launch, _ = method(MOONLIGHTIPR, '_launch')
        state = self.state(True)
        state.running = lambda: True
        launch(state)
        self.assertEqual(self.later, [])

    def test_alone_a_session_starts(self):
        for path in (PERSISTENT, MOONLIGHTIPR):
            with self.subTest(path=path.name):
                text = path.read_text(encoding='utf-8')
                self.assertIn('clear_to_start', text[text.index('    def __init__'):text.index('    def running')])

    def test_moonlightipr_ended_now_starts_nothing_again(self):
        end_now, _ = method(MOONLIGHTIPR, 'end_now')
        calls = []
        state = SimpleNamespace(idle=SimpleNamespace(cancel=lambda: calls.append('idle')), latest={'id': 3},
                                sent=1, current=2, stopping=False, running=lambda: True,
                                _drop_held=lambda again: calls.append(('drop', again)),
                                _abandon=lambda: calls.append('abandon'),
                                process=SimpleNamespace(kill=lambda: calls.append('kill')))
        end_now(state)
        self.assertEqual((state.latest, state.sent, state.current, state.stopping), (None, None, None, True))
        self.assertEqual(calls, ['idle', ('drop', False), 'abandon', 'kill'])

    def test_the_session_ended_now_is_stopped(self):
        _, source = method(PERSISTENT, 'end_now')
        self.assertIn('self.stop()', source)


class Window(unittest.TestCase):
    def panel(self, rendering):
        self.calls = []
        return SimpleNamespace(disposed=False, _settle_token=object(), _rendering=rendering,
                               sequence=SimpleNamespace(stop=lambda: self.calls.append('sequence')),
                               _set_rendering=lambda now: self.calls.append(('rendering', now)),
                               status=SimpleNamespace(setText=self.calls.append))

    def test_a_render_under_way_says_stopped_and_nothing_more(self):
        scene_left, _ = method(PANEL, '_scene_left')
        panel = self.panel(True)
        scene_left(panel, 'MoonRay XPU2')
        self.assertIsNone(panel._settle_token)
        self.assertEqual(self.calls, ['sequence', ('rendering', False), 'Stopped.'])

    def test_nothing_rendering_nothing_said(self):
        scene_left, _ = method(PANEL, '_scene_left')
        scene_left(self.panel(False), 'MoonRay XPU2')
        self.assertEqual(self.calls, ['sequence'])

    def test_the_window_and_the_material_preview_are_told(self):
        panel = PANEL.read_text(encoding='utf-8')
        self.assertIn('self.renderer.scene_left.connect(self._scene_left)', panel)
        self.assertIn('self.renderer.output_elsewhere=lambda:self.sequence is not None and self.sequence.running', panel)
        preview = (PACKAGE / 'material_preview.py').read_text(encoding='utf-8')
        self.assertIn('self.renderer.scene_left.connect(self._scene_left)', preview)

    def test_the_material_preview_quietly(self):
        scene_left, _ = method(PACKAGE / 'material_preview.py', '_scene_left')
        said = []
        for rendering, expected in ((object(), ['Stopped.']), (None, [])):
            with self.subTest(rendering=rendering):
                del said[:]
                idled = []
                preview = SimpleNamespace(rendering=rendering, closed=False, status=SimpleNamespace(setText=said.append),
                                          idle=lambda: idled.append(1))
                scene_left(preview)
                self.assertEqual((said, idled), (expected, [1]))

    def test_what_was_read_is_kept_for_the_scene_it_was_read_from(self):
        panel = PANEL.read_text(encoding='utf-8')
        self.assertNotIn('modo.Scene().renderItem.id==self._scene_id', panel)
        self.assertNotIn('modo.Scene().renderItem.id!=self._scene_id', panel)
        _, mark = method(PANEL, '_scene_mark')
        self.assertIn('scene_watch.identity()', mark)
        _, key = method(PANEL, '_capture_key')
        self.assertIn('self._scene_mark()', key)


if __name__ == '__main__':
    unittest.main()

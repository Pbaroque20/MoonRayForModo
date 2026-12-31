# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The preview window's takes (takes): which finished renders are kept and which are let go of, what two of them differ in, a take's
render settings put back into the scene, and their pictures on the drive and in memory. The strip itself, over stand-ins for
Modo's window: tools/check_takes.py, with Modo's own Qt."""
import ast
import copy
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tests'))
from moonray_modo import disk_work, scene_settings, takes, xpu2_sampling  # noqa: E402

ONE, TWO = 'scene-1', 'scene-2'


def settings(**changed):
    """A scene's complete render settings, with some of them changed ({group: {name: value}}, or a value)."""
    stored = {}
    for name, value in changed.items():
        stored[name] = dict(value) if isinstance(value, dict) else value
    return scene_settings.complete(stored)


class Kept(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.store = takes.Store()
        self.addCleanup(self.store.clear)
        self.told = []
        self.store.listeners.append(lambda: self.told.append(len(self.store.takes)))
        # What goes to the thread beside Modo's is done at once.
        patch = mock.patch.object(disk_work, 'later', lambda do, *arguments: do(*arguments))
        patch.start()
        self.addCleanup(patch.stop)

    def frame(self, name, root=None, **more):
        folder = (root or self.folder / 'window') / name
        folder.mkdir(parents=True)
        (folder / 'beauty.exr').write_bytes(name.encode() * 10)
        return dict({'folder': folder, 'files': {'beauty': folder / 'beauty.exr'}, 'snapshot': {'width': 8}, 'runtime': 'runtime'}, **more)

    def add(self, name, scene=ONE, **more):
        return self.store.add(scene, self.frame(name), 'xpu2', settings(), **more)

    def numbers(self, scene=ONE):
        return [take.number for take in self.store.of(scene)]


class Which(Kept):
    def test_the_last_ten_of_a_scene(self):
        self.add('other', TWO)
        for place in range(12):
            self.add('one-%d' % place)
        self.assertEqual(self.numbers(), list(range(3, 13)))
        self.assertEqual(self.numbers(TWO), [1], 'counted a scene at a time')
        self.assertEqual(self.told[-1], 11)

    def test_the_one_chosen_as_a_goes_last(self):
        self.add('first').held = True
        for place in range(11):
            self.add('one-%d' % place)
        self.assertEqual(self.numbers(), [1] + list(range(4, 13)))

    def test_no_more_than_the_drive_has_room_for(self):
        for place in range(4):
            self.add('one-%d' % place).bytes = takes.BYTES // 3
        self.assertTrue(self.store.weigh())
        self.assertEqual(self.numbers(), [2, 3, 4])
        self.assertFalse(self.store.weigh())
        # A fifth of the room there is, that which they take themselves counted with it.
        self.assertTrue(self.store.weigh(free=takes.BYTES))
        self.assertEqual(self.numbers(), [4])
        self.assertFalse(self.store.weigh(free=0), 'the newest is never let go of')

    def test_a_take_removed_a_scene_closed_and_modo_ended(self):
        one = self.add('one')
        two = self.add('two', key='pointer-1')
        self.add('three', TWO, key='pointer-2')
        self.assertTrue(self.store.holds(two.frame))
        self.store.remove(one)
        self.assertEqual((self.numbers(), one.frame), ([2], None))
        more, told = [self.add('more-%d' % place, key='pointer-1') for place in range(3)], len(self.told)
        self.store.remove(*more[:2])
        self.assertEqual((self.numbers(), len(self.told)), ([2, 5], told + 1), 'several at once, told once')
        self.store.remove(more[2])
        self.store.closed('pointer-none')
        self.store.closed('pointer-1')
        self.assertEqual((self.numbers(), self.numbers(TWO)), ([], [1]))
        self.assertEqual(self.add('four').number, 1, 'a scene opened again begins anew')
        root = self.store.root()
        self.assertTrue(root.is_dir())
        self.store.clear()
        self.assertEqual((self.store.takes, root.exists()), ([], False))

    def test_a_listener_that_fails_stops_no_other(self):
        self.store.listeners.insert(0, lambda: 1 / 0)
        self.add('one')
        self.assertEqual(self.told, [1])


class Pictures(Kept):
    def test_those_of_a_window_that_closes_stay(self):
        one, two = self.add('one'), self.store.add(ONE, self.frame('two', self.folder / 'another'), 'xpu2', settings())
        one.frame['stored'] = {'depth': (2, 1, one.frame['folder'] / 'depth.numbers')}
        (one.frame['folder'] / 'depth.numbers').write_bytes(b'n')
        self.assertEqual(self.store.folders(), {one.frame['folder'], two.frame['folder']})
        before = one.frame['folder']
        self.store.leave(self.folder / 'window')
        self.assertFalse(before.exists())
        self.assertEqual(one.frame['folder'].parent, self.store.root())
        self.assertEqual(one.frame['files']['beauty'].read_bytes(), b'one' * 10)
        self.assertEqual(one.frame['stored']['depth'][2].read_bytes(), b'n')
        self.assertEqual(two.frame['folder'], self.folder / 'another/two', 'of another window: left where it is')
        # And goes with its take, being in no window's care any more.
        moved = one.frame['folder']
        self.store.remove(one)
        self.assertFalse(moved.exists())

    def test_numbers_in_memory_go_to_files_once_the_picture_is_not_shown(self):
        frame = {'folder': self.store.root() / 'live', 'files': {}, 'linear': {'beauty': (2, 1, b'x' * 24), 'depth': (2, 1, b'd' * 24)}, 'snapshot': {'width': 2}}
        take = self.store.add(ONE, frame, 'moonlightipr', settings())
        self.store.lighten(frame)
        self.assertEqual((sorted(frame['linear']), frame['snapshot']), (['beauty', 'depth'], {'width': 2}), 'the one on the screen')
        self.store.lighten()
        self.assertEqual(frame['linear'], {})
        self.assertEqual({key: (wide, high, path.read_bytes()) for key, (wide, high, path) in frame['stored'].items()}, {'beauty': (2, 1, b'x' * 24), 'depth': (2, 1, b'd' * 24)})
        self.assertTrue(take.has('depth'))
        self.assertFalse(take.has('alpha'))

    def test_a_take_let_go_of_meanwhile_is_not_written(self):
        frame = {'folder': self.store.root() / 'live', 'files': {}, 'linear': {'beauty': (2, 1, b'x' * 24)}, 'snapshot': {}}
        self.store.put_down(frame)
        self.assertFalse(frame['folder'].exists())

    def test_what_its_picture_needs_of_the_scene_is_kept_and_no_more(self):
        film = {'identity': 'film', 'class': 'VintageFilter', 'parameters': {}}
        scene = {'width': 8, 'asset_settings': {'working_space': 'acescg'}, 'meshes': [{'points': list(range(9000))}], 'materials': [{}],
                 'entities': [film, {'identity': 'light', 'class': 'RectLight', 'parameters': {}}]}
        held = takes.light(scene)
        self.assertEqual(held, {'width': 8, 'asset_settings': {'working_space': 'acescg'}, 'entities': [film], '_light': True})
        self.assertIs(takes.light(held), held)

    @unittest.skipUnless(os.name == 'nt', 'Windows tells by a process id')
    def test_what_a_modo_that_ended_badly_left_is_cleared(self):
        gone = subprocess.Popen([sys.executable, '-c', 'pass'], stdout=subprocess.DEVNULL)
        gone.wait()
        going = subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.read()'], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
        try:
            names = {'MoonRayTakes-%d-a' % gone.pid: False, 'MoonRayBuffers-%d-b' % gone.pid: False, 'MoonRayTakes-%d-c' % going.pid: True,
                     'MoonRayTakes-%d-d' % os.getpid(): True, 'MoonRayBuffers-old': True, 'Another-%d-e' % gone.pid: True}
            for name in names:
                (self.folder / name).mkdir()
            # (A program's number may be given to another at once: then its folder is one of a program that runs.)
            takes.clear_left(parent=self.folder)
            there = {name: (self.folder / name).exists() for name in names}
        finally:
            going.communicate()
        self.assertEqual(there, names)


class Ended(unittest.TestCase):
    """What of the preview's pictures goes into the History by itself (takes_view.Board.finished)."""

    def kept(self, stopped=False, following=False, draft=False, engine='moonray', ipr=False, **frame):
        import ast
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/takes_view.py').read_text(encoding='utf-8')
        node = next(n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef) and n.name == 'finished')
        names = {'takes': SimpleNamespace(STORE=SimpleNamespace(holds=lambda frame: False))}
        exec(compile(ast.Module(body=[node], type_ignores=[]), 'takes_view.py', 'exec'), names)
        taken, frame = [], dict(frame, files={'beauty': 'a file'})
        renderer = SimpleNamespace(using_moonlightipr=ipr, moonlightipr_serial=3, took=(0.0, 0.0), buffers=SimpleNamespace(frame=frame))
        panel = SimpleNamespace(renderer=renderer, _following=following, _playblasting=lambda: None, sequence=None)
        board = SimpleNamespace(panel=panel, begun={'following': following, 'draft': draft, 'engine': engine}, spent=(0.0, 0.0), collecting=None,
                                watch=SimpleNamespace(start=lambda: None), _told=lambda: None, _take=taken.append)
        names['finished'](board, stopped)
        return bool(taken) or board.collecting is not None

    def test_a_render_that_ended(self):
        self.assertTrue(self.kept())
        self.assertTrue(self.kept(engine='moonlightipr', ipr=True))
        self.assertFalse(self.kept(stopped=True))
        self.assertFalse(self.kept(partial=True))

    def test_nothing_of_realtime(self):
        # The user, 2026-12-27: "rhea or RT renders do not accumulate in history unless the user wants to keep render" (Keep
        # Picture).
        for engine, ipr in (('moonray', False), ('moonlightipr', True), ('moonray_ls', False)):
            self.assertFalse(self.kept(following=True, engine=engine, ipr=ipr), engine)
        self.assertFalse(self.kept(draft=True, engine='moonlightipr', ipr=True))


class Compared(unittest.TestCase):
    def take(self, engine='xpu2', values=None, size=(640, 480), sampling=None, name=None, **found):
        values = settings() if values is None else values
        take = takes.Take(1, ONE, {}, engine, values, size=size, sampling=sampling or takes.sampling(engine, values), name=name)
        for attribute, value in found.items():
            setattr(take, attribute, value)
        return take

    def names(self, one, other):
        return [row[:3] for row in takes.rows(one, other)[0]]

    def test_only_what_differs_is_listed(self):
        self.assertEqual(self.names(self.take(), self.take()), [])
        deeper = settings(render={'max_depth': 9, 'max_glossy_depth': 7})
        before = settings()
        self.assertEqual(self.names(self.take(), self.take(values=deeper)),
                         [('Bounces: Total', str(before['render']['max_depth']), '9'), ('Bounces: Glossy', str(before['render']['max_glossy_depth']), '7')])
        self.assertIn(('Picture size', '640 x 480', '320 x 240'), self.names(self.take(), self.take(size=(320, 240))))
        self.assertEqual(self.names(self.take(), self.take(size=None)), [], 'a size that is not known is no other size')

    def test_sampling_is_said_as_each_renderer_takes_it(self):
        values = settings(samples=5, render={'sampling_mode': 2, 'min_adaptive_samples': 16, 'max_adaptive_samples': 256, 'target_adaptive_error': 4})
        self.assertEqual(takes.sampling('moonray', values), ('Adaptive', '16 to 256', '4'))
        self.assertEqual(takes.sampling('moonray', settings(samples=5)), ('Uniform', '25', '-'))
        # MoonRay LS cuts a scene's settings down: as it was rendered, not as the scene has it.
        self.assertEqual(takes.sampling('moonray_ls', values, {'render_settings': {'sampling_mode': 0}, '_pixel_samples': 4}), ('Uniform', '4', '-'))
        self.assertEqual(takes.sampling('moonlightipr', values, gathering=64), ('MoonLightIPR', '64', '-'))
        with mock.patch.object(xpu2_sampling, 'CAMERA', ['']), mock.patch.object(xpu2_sampling, 'realtime_cap', lambda: 0):
            generations = settings(xpu2_generations={'samples': 100, 'noise': 10, 'realtime': 30})
            self.assertEqual(takes.sampling('xpu2', generations), ('Generations', '100 on average', '10'))
            self.assertEqual(takes.sampling('xpu2', generations, realtime=True), ('Generations', '30 on average', '10'), 'realtime has a share of them')
            # What they stop at is called as Render Settings call it, where MoonRay's Target Error is not beside it.
            one, other = (self.take('xpu2', settings(xpu2_generations={'samples': 100, 'noise': noise})) for noise in (10, 20))
            self.assertIn(('Halt at noise', '10', '20'), self.names(one, other))
            self.assertIn(('Target error', '10', '4'), self.names(one, self.take('moonray', values)))

    def test_what_came_of_it_and_which_is_better(self):
        one = self.take(seconds=12.0, samples=16.0, worst=40.0, noise=9.0)
        other = self.take(seconds=75.2, samples=64.0, worst=20.0, noise=None)
        self.assertEqual([row[:4] for row in takes.rows(one, other)[1]],
                         [('Render time', '12 s', '1 m 15 s', 0), ('Samples, average', '16', '64', None), ('Noise, average', '9', '-', None), ('Noise, worst spot', '40', '20', 1)])

    def test_what_else_changed_in_the_scene(self):
        scene = {'camera': {'matrix': [1, 0], 'focal_mm': 35}, 'lights': [{'name': 'key', 'intensity': 2.0}], 'materials': [{'name': 'paint'}], 'meshes': [{'points': list(range(300))}],
                 'entities': [{'class': 'VintageFilter', 'parameters': {'stock': 3}}], 'frame': 4}
        same = copy.deepcopy(scene)
        moved, lit, bent, filmed = (copy.deepcopy(scene) for _ in range(4))
        moved['camera']['matrix'] = [1, 5]
        lit['lights'][0]['intensity'] = 3.0
        bent['meshes'][0]['points'][299] = -1
        bent['frame'] = 5
        filmed['entities'][0]['parameters']['stock'] = 4

        def parts(other, values=None):
            return takes.changed_parts(self.take(parts=takes.scene_parts(scene)), self.take(values=values, parts=takes.scene_parts(other)))
        self.assertEqual(parts(same), [])
        self.assertEqual(parts(moved), ['the camera'])
        self.assertEqual(parts(lit), ['the lights'])
        self.assertEqual(parts(bent), ['the objects', 'the frame'])
        self.assertEqual(parts(filmed), ['the display filters'])
        # Where the lighting settings differ, which are worked into the lights as the scene is read, those say it.
        group, entry = next((group, entry) for group, entry in takes.fields() if group == 'Lighting' and entry['kind'] == 'bool')
        values = settings()
        scene_settings.put(values, entry, not scene_settings.get(values, entry))
        self.assertEqual(parts(lit, values), [])
        self.assertEqual(takes.changed_parts(self.take(), self.take(parts={'camera': 'x'})), [], 'not worked out yet')
        self.assertEqual([takes.listed(names) for names in ([], ['a'], ['a', 'b'], ['a', 'b', 'c'])], ['', 'a', 'a and b', 'a, b and c'])

    def test_what_a_card_says(self):
        self.assertEqual(self.take(seconds=4.21, samples=16.04, worst=19.94, noise=9.94).lines(), ['16 samples', '4.2 s', 'noise 9.9'])
        self.assertEqual(self.take(samples=1.0, sampling=('Uniform', '1', '-')).lines(), ['1 sample', '', ''])
        self.assertEqual(self.take(sampling=('Generations', '16 on average', '10'), by_hand=True).lines(), ['16 on average', 'kept by hand', ''])
        self.assertEqual(self.take(samples=3.0, seconds=7.0, by_hand=True).lines(), ['3 samples', '7.0 s, stopped', ''])
        self.assertEqual(self.take(sampling=('Adaptive', '16 to 64', '10'), measuring=True).lines(), ['16 to 64 samples', '', 'noise ...'])
        self.assertEqual(self.take(sampling=('Realtime', '-', '-')).lines(), ['', '', ''])
        said = self.take(seconds=4.0, whole=9.0, samples=16.0, worst=20.0, noise=5.0, name='XPU2').tip()
        self.assertIn('Render 1: XPU2, 640 x 480', said)
        self.assertIn('Rendered in 4.0 s (9.0 s with the scene made ready)', said)
        self.assertEqual([takes.time_words(value) for value in (None, 0.04, 9.94, 9.96, 59.6, 3599, 3725)], ['-', '0.0 s', '9.9 s', '10 s', '1 m 00 s', '59 m 59 s', '1 h 02 m'])
        self.assertEqual([takes.number_words(value) for value in (None, 3.0, 3.26, 9.96, 128.4)], ['-', '3', '3.3', '10', '128'])


class BroughtBack(unittest.TestCase):
    """A take's settings put into the scene."""

    def take(self, engine='moonray', **changed):
        return takes.Take(1, ONE, {}, engine, settings(**changed))

    def back(self, stored, take):
        changes, said = takes.put_back(stored, take)
        merged = dict(stored, **changes)
        return changes, said, scene_settings.complete(merged)

    def test_only_what_is_another_is_stored(self):
        stored = {'samples': 4, 'render': {'max_depth': 3}, 'display': {'view': 'aces'}}
        take = self.take(samples=8, render={'max_depth': 3, 'sampling_mode': 2})
        changes, said, now = self.back(stored, take)
        self.assertEqual(sorted(changes), ['render', 'samples'])
        self.assertEqual(said, [('Sampling', 'Uniform', 'Adaptive'), ('Pixel Samples', '4', '8')])
        self.assertEqual((now['samples'], now['render']['sampling_mode'], now['render']['max_depth']), (8, 2, 3))
        self.assertEqual(stored, {'samples': 4, 'render': {'max_depth': 3}, 'display': {'view': 'aces'}}, 'what was handed over is as it was')
        self.assertEqual(self.back(dict(stored, **changes), take)[:2], ({}, []), 'there already')

    def test_how_the_picture_is_shown_stays(self):
        take = self.take(display={'view': 'raw', 'exposure': 2.0})
        self.assertEqual(takes.put_back({}, take), ({}, []))

    def test_what_another_renderer_has_stays(self):
        # MoonRay's take says nothing of XPU2's samples, nor MoonLightIPR's of how MoonRay samples.
        self.assertEqual(takes.put_back({}, self.take(xpu2_generations={'samples': 400})), ({}, []))
        self.assertEqual(takes.put_back({}, self.take('moonlightipr', samples=9)), ({}, []))
        self.assertEqual(sorted(takes.put_back({}, self.take('xpu2', xpu2_generations={'samples': 400}))[0]), ['xpu2_generations'])

    def test_two_that_put_one_another_out(self):
        for stored, wanted in (({'denoising': {'engine': 'optix', 'safe': True}}, {'engine': 'optix', 'smart': 'fine', 'safe': False}),
                               ({'denoising': {'engine': 'optix', 'smart': 'fine'}}, {'engine': 'optix', 'smart': 'off', 'safe': True})):
            now = self.back(stored, self.take(denoising=wanted))[2]['denoising']
            self.assertEqual({name: now[name] for name in wanted}, wanted)

    def test_a_change_taken_back(self):
        stored = {'samples': 4, 'render': {'max_presence_depth': 0}, 'display': {'view': 'aces'}}
        made = dict(stored, samples=8, render={'max_presence_depth': 16, 'max_depth': 6, 'max_mirror_depth': 6})
        before, after = scene_settings.complete(stored), scene_settings.complete(made)
        changes, said = takes.taken_back(made, before, after)
        self.assertEqual(scene_settings.complete(dict(made, **changes)), before)
        self.assertEqual(said, [('Pixel Samples', '8', '4'), ('Bounces: Total', '6', '4'), ('Bounces: Mirror / Refraction', '6', '4'), ('Bounces: Presence', '16', '0')])
        self.assertEqual(made['render']['max_depth'], 6, 'what was handed over is as it was')
        # What was changed by hand since stays, whatever it is, and so does how the picture is shown.
        later = dict(made, render=dict(made['render'], max_depth=9, max_diffuse_depth=5), display={'view': 'raw'})
        changes, said = takes.taken_back(later, before, after)
        self.assertEqual((sorted(changes), [name for name, _, _ in said]), (['render', 'samples'], ['Pixel Samples', 'Bounces: Mirror / Refraction', 'Bounces: Presence']))
        now = scene_settings.complete(dict(later, **changes))['render']
        self.assertEqual([now[key] for key in ('max_depth', 'max_diffuse_depth', 'max_mirror_depth', 'max_presence_depth')], [9, 5, 4, 0])
        # Taken out already, by Undo.
        self.assertEqual(takes.taken_back(stored, before, after), ({}, []))
        # Two that put one another out.
        smart, safe = ({'denoising': dict({'engine': 'optix'}, **held)} for held in ({'smart': 'fine'}, {'smart': 'off', 'safe': True}))
        for one, other in ((smart, safe), (safe, smart)):
            changes, _ = takes.taken_back(other, scene_settings.complete(one), scene_settings.complete(other))
            self.assertEqual(scene_settings.complete(dict(other, **changes)), scene_settings.complete(one))


class UnderTheMouse(unittest.TestCase):
    """What a click or the mouse coming in has made anew is there until Qt is done with that event (the user, 2026-12-30: "modo just
    crashed", in the Diagnostics; tools/check_takes.py tries it with real mouse events in Modo's own Qt)."""
    package = ROOT / 'kit/MoonRayForModo/python/moonray_modo'

    def test_no_scroll_area_deletes_what_it_shows(self):
        # QScrollArea.setWidget deletes what the area had, at once. Once, as the area is made, there is nothing: anywhere else that is taken out
        # first, and deleted later.
        made, taken = set(), set()
        for path in sorted(self.package.glob('*.py')):
            source = path.read_text(encoding='utf-8')
            for function in (node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.FunctionDef)):
                calls = [node for node in ast.walk(function) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)]
                if any(call.func.attr == 'setWidget' and len(call.args) == 1 for call in calls):
                    named = {call.func.attr for call in calls}
                    (taken if {'takeWidget', 'deleteLater'} <= named else made).add((path.stem, function.name))
        self.assertEqual({module for module, _ in taken}, {'material_editor'})
        self.assertEqual({where for where in made if where[1] != '__init__'}, {('editor_style', 'page')})

    def test_a_pane_of_the_diagnostics_goes_later(self):
        source = (self.package / 'takes_view.py').read_text(encoding='utf-8')
        put = source.split('    def _put(self, whole):')[1].split('\n    def ')[0]
        self.assertIn('before.deleteLater()', put)
        self.assertIn('held.removeWidget(before)', put)
        self.assertEqual(source.count('self.area.setWidget('), 1)
        self.assertIn('self.area.setWidget(self.inside)', source)


if __name__ == '__main__':
    unittest.main()

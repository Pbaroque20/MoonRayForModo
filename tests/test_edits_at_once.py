# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Realtime on and its edits shown sooner (the user, 2026-12-23, of Rhea: "there should only be one scene load and near
immediate feedback like MoonLightIPR"). On a car of 73 meshes and 1.5 million polygons realtime took 15 s to come on and
a camera's move at rest 2 s to show: the same questions about the runtime asked by every Modo anew (kept_answers), the
meshes worked on only once all were read (ahead), the geometry's binary file put together and copied at every edit
(rdlb.Pieces, persistent._dispatch), and the whole scene written again for a camera that moved (camera_text).
tools/probe_gui_rt_start.py measures it in a test Modo."""
import ast
import copy
import io
import json
import os
import struct
import sys
import tempfile
import threading
import types
import unittest
from array import array
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
sys.path.insert(0, str(PACKAGE.parent))
from moonray_modo import ahead, camera_text, face_tags, geometry, kept_answers, moonlightipr_detail, rdla, rdlb, rows, scene_digest
from moonray_modo.scene_delta import difference
from test_bucket_settings import persistent_session


def quad(name, size=1.0, tags=None):
    """A grid of four polygons, its own lists."""
    vertices = [[x * size, y * size, 0.1 * x * y] for y in range(3) for x in range(3)]
    faces = [[0, 1, 4, 3], [1, 2, 5, 4], [3, 4, 7, 6], [4, 5, 8, 7]]
    mesh = {'name': name, 'vertices': vertices, 'faces': faces, 'uvs': [[i / 8.0, 0.5] for i in range(16)], 'material': ''}
    if tags:
        mesh['face_materials'] = list(tags)
    return mesh


def placed(x):
    return [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, 0.0, 5.0, 1]


def snapshot(x=0.0, base='aaaa1111', **more):
    """A scene as the renderer writes it, its files under a render's own name."""
    scene = {'camera': {'identity': 'cam', 'matrix': placed(x), 'focal_mm': 50, 'film_mm': 36}, 'meshes': [quad('a'), quad('b', 2.0)],
             'preview_buffer': 'beauty', 'preview_buffer_files': {'beauty': 'C:/Temp/Kit-1/%s.beauty.exr' % base}}
    scene.update(more)
    return scene


class KeptAnswers(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        local = patch.dict(os.environ, LOCALAPPDATA=self.folder.name)
        local.start()
        self.addCleanup(local.stop)
        self.forget()
        self.addCleanup(self.forget)
        self.file = Path(self.folder.name) / 'a.dll'
        self.file.write_bytes(b'one')
        self.made = []

    def forget(self):
        """As another Modo begins."""
        kept_answers._held.clear()
        kept_answers._asking.clear()

    def ask(self, answer=True, **more):
        return kept_answers.ask('dlls', kept_answers.stamp([self.file]), lambda: self.made.append(1) or answer, **more)

    def test_made_once_while_the_files_stand(self):
        self.assertIs(self.ask(), True)
        self.assertIs(self.ask(), True)
        self.forget()
        self.assertIs(self.ask(), True)    # the next Modo's too
        self.assertEqual(len(self.made), 1)

    def test_made_again_where_a_file_changed(self):
        self.ask()
        self.file.write_bytes(b'another build')
        self.assertIs(self.ask(False), False)
        self.forget()
        self.assertIs(self.ask(), False)
        self.assertEqual(len(self.made), 2)

    def test_a_file_that_is_not_there_is_part_of_the_stamp(self):
        there = kept_answers.stamp([self.file])
        self.file.unlink()
        self.assertNotEqual(kept_answers.stamp([self.file]), there)
        self.assertNotEqual(kept_answers.stamp([], 'both'), kept_answers.stamp([], 'gpu'))

    def test_an_answer_that_does_not_last_is_made_each_time(self):
        for _ in range(2):    # shaders not compiled yet: asked again, so that compiling them shows
            self.assertEqual(self.ask(['none', ''], lasting=lambda answer: answer[0] == 'current'), ['none', ''])
        self.assertEqual(len(self.made), 2)
        self.assertEqual(self.ask(['current', ''], lasting=lambda answer: answer[0] == 'current'), ['current', ''])
        self.forget()
        self.assertEqual(self.ask(None), ['current', ''])

    def test_a_damaged_file_is_no_answer(self):
        path = Path(self.folder.name) / 'MoonRayForModo' / 'answers.json'
        path.parent.mkdir()
        for text in ('{"dlls": ', '[1, 2]', '{"dlls": 5}'):
            self.forget()
            path.write_text(text, encoding='utf-8')
            self.assertIs(self.ask(), True)
        self.assertEqual(len(self.made), 3)

    def test_two_threads_make_it_once(self):
        begun, go = threading.Event(), threading.Event()

        def make():
            self.made.append(1)
            begun.set()
            go.wait(5)
            return 'answer'
        said = []
        threads = [threading.Thread(target=lambda: said.append(kept_answers.ask('slow', 'stamp', make))) for _ in range(2)]
        threads[0].start()
        self.assertTrue(begun.wait(5))
        threads[1].start()
        go.set()
        for thread in threads:
            thread.join(5)
        self.assertEqual((said, len(self.made)), (['answer', 'answer'], 1))

    def test_the_newest_are_kept(self):
        for i in range(kept_answers.KEPT + 3):
            kept_answers.ask('runtime %d' % i, 'stamp', lambda: i)
        held = json.loads((Path(self.folder.name) / 'MoonRayForModo' / 'answers.json').read_text(encoding='utf-8'))
        self.assertEqual(len(held), kept_answers.KEPT)
        self.assertIn('runtime %d' % (kept_answers.KEPT + 2), held)
        self.assertNotIn('runtime 0', held)

    def test_who_asks(self):
        source = (PACKAGE / 'native.py').read_text(encoding='utf-8')
        self.assertIn("kept_answers.ask('xpu2 shaders '", source)
        self.assertIn("lambda answer: answer[0] == 'current'", source)


class BinaryFileInPieces(unittest.TestCase):
    def test_the_same_file(self):
        with rdlb.collecting() as sink:
            rdla.scene_text(snapshot())
        pieces = sink.pieces()
        # As it was put together before: each object's header, values and ends in one string.
        records = []
        for held in sink.objects.values():
            body = rdlb.text(held.klass) + rdlb.text(held.name) + b''.join(held.parts) + rdlb.vl(0) + b'\x00'
            records.append(struct.pack('<Q', 8 + len(body)) + body)
        manifest = rdlb.vl(len(records)) + b''.join(rdlb.vl(rdlb.SCENE_OBJECT_2) + rdlb.vl(len(r)) for r in records)
        manifest = struct.pack('<Q', 8 + len(manifest)) + manifest
        whole = struct.pack('>QQ', len(manifest), sum(map(len, records))) + manifest + b''.join(records)
        self.assertEqual(len(records), 2)
        self.assertEqual(bytes(pieces), whole)
        self.assertEqual((len(pieces), sink.payload()), (len(whole), whole))
        out = io.BytesIO()
        pieces.write_to(out)
        self.assertEqual(out.getvalue(), whole)

    def test_a_kept_list_is_not_copied(self):
        with rdlb.collecting() as sink:
            sink.object('RdlMeshGeometry', '/a').add(rdlb.VEC3F_VECTOR, 'vertex_list_0', held := rdlb.float_list([[1, 2, 3]] * 50, 3))
        self.assertTrue(any(part is held for part in sink.pieces().parts))

    def test_put_into_a_file_or_memory(self):
        put = _function('persistent.py', '_put')
        with rdlb.collecting() as sink:
            sink.object('RdlMeshGeometry', '/a').add(rdlb.INT_VECTOR, 'face_vertex_count', rdlb.int_list([4]))
        for payload in (sink.pieces(), sink.payload()):
            out = io.BytesIO()
            put(payload, out)
            self.assertEqual(out.getvalue(), sink.payload())


def _function(name, function, **names):
    """One function of a module, with names standing in for the module's own."""
    source = (PACKAGE / name).read_text(encoding='utf-8')
    node = next(n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef) and n.name == function)
    namespace = dict(names, __name__='moonray_modo.' + name[:-3], __package__='moonray_modo')
    exec(compile(ast.Module(body=[node], type_ignores=[]), name, 'exec'), namespace)
    return namespace[function]


class CameraAlone(unittest.TestCase):
    """The text of a scene whose camera alone moved, made from the text the session holds."""

    def applied(self, scene, *more):
        arguments = (scene, 640, 360) + more
        with rdlb.collecting():
            return {'id': 1, 'text': rdla.scene_text(*arguments), 'again': arguments}

    def written(self, scene, *more):
        with rdlb.collecting():
            return rdla.scene_text(scene, 640, 360, *more)

    def test_as_the_whole_scene_would_be_written(self):
        before = self.applied(snapshot(0.0))
        after = snapshot(1.25, 'bbbb2222', _moved_alone=True)
        text = camera_text.moved(before, (after, 640, 360))
        self.assertEqual(text, self.written(snapshot(1.25, 'bbbb2222')))
        delta = difference(before['text'], text)
        self.assertIn('["node_xform"]', delta)
        self.assertIn('bbbb2222.beauty.exr', delta)
        self.assertNotIn('RdlMeshGeometry', delta)

    def test_from_one_move_to_the_next(self):
        first = self.applied(snapshot(0.0))
        second = (snapshot(1.0, 'bbbb2222'), 640, 360)
        held = {'id': 2, 'text': camera_text.moved(first, second), 'again': second}
        self.assertEqual(camera_text.moved(held, (snapshot(-3.5, 'cccc3333'), 640, 360)), self.written(snapshot(-3.5, 'cccc3333')))

    def test_ready_to_send_as_the_whole_comparison_has_it(self):
        # The blocks a move touches compared alone (step), on Modo's own thread: the same text, the same change.
        def more(scene, name):
            scene['aovs'] = ['normal', 'depth']
            scene['preview_buffer_files'].update({key: 'C:/Temp/Kit-1/%s.%s.exr' % (name, key) for key in ('normal', 'depth')})
            scene['_rhea_outputs'] = 'C:/Temp/Kit-1/%s.rhea.exr' % name
            return scene
        for scenes in ((snapshot(0.0), snapshot(1.25, 'bbbb2222'), snapshot(1.25, 'cccc3333')),
                       (more(snapshot(0.0, 'aaaa1111'), 'aaaa1111'), more(snapshot(-2.0, 'bbbb2222'), 'bbbb2222'))):
            held = self.applied(scenes[0])
            for scene in scenes[1:]:
                text, delta = camera_text.step(held, (scene, 640, 360))
                self.assertEqual(text, self.written(scene))
                self.assertEqual(delta, difference(held['text'], text))
                held = {'id': 2, 'text': text, 'again': (scene, 640, 360)}
        self.assertNotIn('["node_xform"]', camera_text.step(self.applied(snapshot(1.0)), (snapshot(1.0, 'bbbb2222'), 640, 360))[1])
        self.assertIsNone(camera_text.step(self.applied(snapshot(0.0)), (snapshot(1.0, preview_buffer='normal'), 640, 360)))

    def test_a_name_outside_the_blocks_goes_whole(self):
        # A text not as the scene writes it: nothing is guessed.
        before = self.applied(snapshot(0.0, 'aaaa1111'))
        for text in (before['text'] + '-- aaaa1111\n', 'aaaa1111 = 5\n' + before['text']):
            self.assertIsNone(camera_text.step(dict(before, text=text), (snapshot(1.0, 'bbbb2222'), 640, 360)))

    def test_sent_on_modos_own_thread(self):
        source = (PACKAGE / 'render.py').read_text(encoding='utf-8')
        begin = source[source.index('def _begin_pass'):source.index('def _quitting')]
        self.assertLess(begin.index('camera_text.step(applied,arguments)'), begin.index('SceneWriter(arguments'))
        self.assertIn("if moved and len(applied.get('text') or '')<=camera_text.AT_ONCE:", begin)

    def test_anything_else_goes_whole(self):
        before = self.applied(snapshot(0.0))
        meshes = snapshot(1.0)
        meshes['meshes'][0]['vertices'][0][0] = 9.0
        focal = snapshot(1.0)
        focal['camera']['focal_mm'] = 85
        blurred = snapshot(1.0)
        blurred['camera']['matrix_close'] = placed(2.0)
        for other in (meshes, focal, blurred, snapshot(1.0, lights=[{'type': 'x'}]), snapshot(1.0, preview_buffer='normal')):
            self.assertIsNone(camera_text.moved(before, (other, 640, 360)))
        self.assertIsNone(camera_text.moved(before, (snapshot(1.0), 800, 450)))    # another size
        self.assertIsNone(camera_text.moved(None, (snapshot(1.0), 640, 360)))
        self.assertIsNone(camera_text.moved(dict(before, again=None), (snapshot(1.0), 640, 360)))

    def test_other_files_go_whole(self):
        before = self.applied(snapshot(0.0))
        more = snapshot(1.0, 'bbbb2222')
        more['preview_buffer_files']['depth'] = 'C:/Temp/Kit-1/bbbb2222.depth.exr'
        self.assertIsNone(camera_text.moved(before, (more, 640, 360)))

    def test_notices_do_not_count(self):
        before = self.applied(snapshot(0.0, warnings=['one']))
        self.assertIsNotNone(camera_text.moved(before, (snapshot(1.0, warnings=['two', 'three']), 640, 360)))

    def test_a_moonray_camera_rendered_through(self):
        def entity(x):
            return {'identity': 'lens', 'class': 'PerspectiveCamera', 'matrix': placed(x), 'parameters': {}}
        old, new = {'camera': {'identity': 'lens'}, 'entities': [entity(0.0)]}, {'camera': {'identity': 'lens'}, 'entities': [entity(1.0)]}
        self.assertTrue(camera_text._records(old, new))
        changed = copy.deepcopy(new)
        changed['entities'][0]['parameters'] = {'focal': 85}
        self.assertFalse(camera_text._records(old, changed))
        other = {'camera': {'identity': 'cam'}, 'entities': [entity(1.0)]}
        with patch('moonray_modo.entities.render_camera', return_value=None):
            self.assertFalse(camera_text._records({'camera': {'identity': 'cam'}, 'entities': [entity(0.0)]}, other))


class SceneWriterWays(unittest.TestCase):
    """render.SceneWriter's three: the whole scene, a camera's move made from the text applied, and the check after one."""

    def write(self, arguments, applied=None, **ways):
        run = _function('render.py', 'run', rdla=rdla, native=SimpleNamespace(binary_geometry=lambda: True), binary_sessions=lambda runtime: True,
                        forgotten=lambda function: function)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        worker = SimpleNamespace(arguments=arguments, path=Path(folder.name) / 'scene.rdla', context=({'runtime': 'r'},), generation=2,
                                 applied=applied, prepared=None, outcome=None, abandoned=False, moved=False, check=False)
        worker.__dict__.update(ways)
        run(worker)
        return worker

    def test_a_move_writes_no_geometry(self):
        first = self.write((snapshot(0.0), 640, 360))
        self.assertTrue(first.prepared['binary'])
        applied = {'id': 1, 'text': first.outcome[0], 'again': first.arguments}
        moved = self.write((snapshot(2.0, 'bbbb2222', _moved_alone=True), 640, 360), applied, moved=True)
        whole = self.write((snapshot(2.0, 'bbbb2222'), 640, 360), applied)
        self.assertEqual(moved.outcome, whole.outcome)
        self.assertEqual(moved.prepared['delta'], whole.prepared['delta'])
        self.assertIsNone(moved.prepared['binary'])
        self.assertTrue(moved.prepared['moved'])
        self.assertIs(moved.prepared['base'], applied)
        # The check after it writes the same text whole, and nothing else.
        check = self.write(moved.arguments, check=True)
        self.assertEqual((check.outcome, check.prepared), (moved.outcome, None))

    def test_more_than_the_camera_is_written_whole(self):
        first = self.write((snapshot(0.0), 640, 360))
        applied = {'id': 1, 'text': first.outcome[0], 'again': first.arguments}
        other = snapshot(2.0, 'bbbb2222')
        other['meshes'][1]['vertices'][0][2] = 4.0
        worker = self.write((other, 640, 360), applied, moved=True)
        self.assertNotIn('moved', worker.prepared)
        self.assertTrue(worker.prepared['binary'])
        self.assertIn('vertex_list_0', worker.prepared['delta'])


class SentToTheSession(unittest.TestCase):
    """What a loaded session is handed at an edit (persistent.Session._dispatch)."""

    def dispatch(self, xpu2, text='text -- rdlb ["vertex_list_0"] 00', binary=b'geometry', delta='edit', base=True, **state):
        Session = persistent_session()
        applied = {'id': 1, 'text': 'old'}
        prepared = {'base': applied if base else {'id': 0}, 'delta': delta, 'delta_bytes': delta and delta.encode(), 'full_bytes': b'full', 'binary': binary}
        request = {'id': 3, 'text': text, 'prepared': prepared, 'again': ({}, 640, 360)}
        self.wrote = []
        held = SimpleNamespace(latest=request, applied=applied, root=Path('.'), scene_memory=True, command_channel=Mock(), status=Mock(), output=Mock(),
                               closed=False, xpu2_active=xpu2, _write_scene=lambda r, suffix, text, payload=None: self.wrote.append(suffix) or suffix,
                               _write_binary=lambda r, payload, memory: self.wrote.append('binary') or 'binary',
                               _write_again=lambda r: self.wrote.append('again'), **state)
        held._dispatch = lambda: Session._dispatch(held)
        with patch.dict(Session._dispatch.__globals__, difference=Mock(return_value=None), live=lambda delta: False):
            Session._dispatch(held)
        return held.command_channel.send.call_args[0][0].split('\n') if held.command_channel.send.called else None

    def test_xpu2_is_handed_the_change_alone(self):
        command = self.dispatch(True)
        self.assertEqual(self.wrote, ['delta'])
        self.assertEqual(command[:4], ['3', 'delta', 'delta', 'none'])

    def test_moonray_is_handed_the_scene_beside_it(self):
        command = self.dispatch(False)
        self.assertEqual(sorted(self.wrote), ['binary', 'delta', 'full'])
        self.assertEqual(command[1], 'delta')
        self.assertEqual(command[3], 'full|binary')

    def test_a_scene_that_must_go_whole_is_whole(self):
        # Made for a camera's move, its geometry is not in it: written again first, not loaded without its meshes.
        self.assertIsNone(self.dispatch(True, binary=None, delta=None))
        self.assertEqual(self.wrote, ['again'])

    def test_what_is_whole(self):
        complete = _function('persistent.py', '_complete')
        marked = 'RdlMeshGeometry("/a") {\n  -- rdlb ["vertex_list_0"] 0123\n}\n'
        self.assertFalse(complete({'text': marked, 'prepared': None}))
        self.assertFalse(complete({'text': marked, 'prepared': {'binary': None, 'moved': True}}))
        self.assertTrue(complete({'text': marked, 'prepared': {'binary': b'x'}}))
        self.assertTrue(complete({'text': marked, 'prepared': {'split': (b't', b'x')}}))
        self.assertTrue(complete({'text': 'RdlMeshGeometry("/a") {\n}\n', 'prepared': None}))


@unittest.skipUnless(sys.platform == 'win32', 'a Windows mapping')
class WorkHeldForAnEdit(unittest.TestCase):
    """XPU2's work on its frame at rest waits while an edit is read in Modo: the picture is out of date with it, and beside
    eleven busy threads Modo's own read a car nearly twice as slowly (2026-12-23)."""

    def channel(self):
        from moonray_modo.session_channel import Channel
        channel = Channel()
        self.addCleanup(channel.close)
        return channel

    def until(self, channel):
        return struct.unpack('<Q', channel.memory[channel.HELD:channel.HELD + 8])[0]

    def test_until_a_moment_or_let_go(self):
        channel = self.channel()
        self.assertEqual(self.until(channel), 0)
        now = channel.api.GetTickCount64()
        channel.hold(True)
        self.assertTrue(now + 2400 <= self.until(channel) <= now + 2700, (now, self.until(channel)))
        channel.hold(False)
        self.assertEqual(self.until(channel), 0)

    def test_no_command_reaches_it(self):
        channel = self.channel()
        channel.hold(True)
        held = self.until(channel)
        channel.send('x' * (channel.HELD - 4))
        self.assertEqual(self.until(channel), held)
        self.assertEqual(struct.unpack('<I', channel.memory[:4])[0], channel.HELD - 4)
        with self.assertRaises(ValueError):
            channel.send('x' * (channel.HELD - 3))

    def test_xpu2_alone_is_asked(self):
        Session = persistent_session()
        for active, channel, asked in ((True, Mock(), 1), (False, Mock(), 0), (True, None, 0)):
            Session.hold_work(SimpleNamespace(xpu2_active=active, command_channel=channel), True)
            if channel is not None:
                self.assertEqual(channel.hold.call_count, asked)
        # A session just closing: its mapping is gone, and nothing is asked of it.
        Session.hold_work(SimpleNamespace(xpu2_active=True, command_channel=Mock(hold=Mock(side_effect=ValueError))), True)

    def test_the_sending_ends_it(self):
        sent = []
        channel = SimpleNamespace(send=lambda text: sent.append('sent'), hold=lambda on: sent.append(on))
        Session = persistent_session()
        applied = {'id': 1, 'text': 'old'}
        request = {'id': 3, 'text': 'text', 'prepared': {'base': applied, 'delta': 'edit', 'delta_bytes': b'edit', 'full_bytes': b'full', 'binary': None}}
        state = SimpleNamespace(latest=request, applied=applied, root=Path('.'), scene_memory=True, command_channel=channel, status=Mock(), output=Mock(),
                                closed=False, xpu2_active=True, _write_scene=lambda r, suffix, text, payload=None: suffix)
        with patch.dict(Session._dispatch.__globals__, live=lambda delta: False):
            Session._dispatch(state)
        self.assertEqual(sent, ['sent', False])

    def test_an_edit_on_its_way_keeps_it(self):
        hold = _function('render.py', 'hold_work')
        for on, writer, pending, asked in ((True, None, None, [True]), (True, object(), None, [True]), (False, None, None, [False]),
                                           (False, object(), None, []), (False, None, {'mode': 'auto'}, [])):
            asks = []
            hold(SimpleNamespace(writer=writer, pending=pending, session=SimpleNamespace(hold_work=asks.append)), on)
            self.assertEqual(asks, asked, (on, writer, pending))

    def test_heard_once_a_look(self):
        hear = _function('changes.py', '_hear')
        heard = []
        state = SimpleNamespace(heard=lambda: heard.append(1), _told=False)
        hear(state)
        hear(state)
        self.assertEqual(heard, [1])
        state._told = False   # looked at (consume)
        hear(state)
        self.assertEqual(heard, [1, 1])
        hear(SimpleNamespace(heard=None, _told=False))
        hear(SimpleNamespace(heard=Mock(side_effect=RuntimeError), _told=False))   # nothing of it reaches Modo

    def test_only_while_the_preview_follows(self):
        heard = _function('panel.py', '_edit_heard')
        for following, disposed, asked in ((True, False, [True]), (False, False, []), (True, True, [])):
            asks = []
            heard(SimpleNamespace(_following=following, disposed=disposed, renderer=SimpleNamespace(hold_work=asks.append)))
            self.assertEqual(asks, asked)


class PathsAsked(unittest.TestCase):
    """Where a texture's path leads is asked of Windows once in a while, not for every map of every material at every edit."""

    def setUp(self):
        from moonray_modo import textures
        self.textures = textures
        held = dict(textures._ABSOLUTE)
        textures._ABSOLUTE.clear()
        self.addCleanup(lambda: (textures._ABSOLUTE.clear(), textures._ABSOLUTE.update(held)))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.asked = []
        resolve = Path.resolve
        asking = patch.object(Path, 'resolve', lambda path, *a, **k: self.asked.append(path) or resolve(path, *a, **k))
        asking.start()
        self.addCleanup(asking.stop)

    def test_asked_once(self):
        way = self.folder / 'textures' / '..' / 'body.png'
        for name in (way, str(way)):
            self.assertEqual(self.textures.asset_path(name), self.folder / 'body.png')
        self.assertEqual(len(self.asked), 1)
        with patch.object(self.textures, 'RESOLVED_FRESH', 0.0):
            self.textures.asset_path(way)
        self.assertEqual(len(self.asked), 2)

    def test_tiles_keep_their_pattern(self):
        way = self.folder / 'textures' / '..' / 'body.<UDIM>.png'
        for _ in range(2):
            self.assertEqual(self.textures.asset_path(way), self.folder / 'body.<UDIM>.png')
        self.assertEqual(len(self.asked), 1)

    def test_from_the_current_folder(self):
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.folder)
        self.assertEqual(self.textures.asset_path('body.png'), self.folder / 'body.png')
        (self.folder / 'other').mkdir()
        os.chdir(self.folder / 'other')
        self.assertEqual(self.textures.asset_path('body.png'), self.folder / 'other' / 'body.png')
        os.chdir(here)


class Ahead(unittest.TestCase):
    """The meshes' work done while Modo is read (ahead.py): the same scene written, whoever did it."""

    def text(self, scene):
        with rdlb.collecting() as sink:
            return rdla.scene_text(scene), sink.payload()

    def scene(self):
        tagged = snapshot()
        tagged['meshes'].append(quad('c', 3.0, ['red', 'red', 'blue', 'gone']))
        tagged['materials'] = {tag: {'color': [0.5, 0.2, 0.1]} for tag in ('red', 'blue')}
        return tagged

    def test_the_same_text(self):
        plain = self.text(self.scene())
        scene = self.scene()
        for mesh in scene['meshes']:
            ahead.take(mesh, frozenset(scene['materials']) | {''})
        self.assertEqual(self.text(scene), plain)

    def test_the_writing_waits(self):
        begun, go, done = threading.Event(), threading.Event(), []

        def prepare(mesh, materials=()):
            begun.set()
            go.wait(5)
            done.append(mesh['name'])
        with patch.object(ahead, 'prepare', prepare):
            ahead.take(quad('a'))
            ahead.take(quad('b'))
            self.assertTrue(begun.wait(5))
            threading.Timer(0.05, go.set).start()
            ahead.wait()
        self.assertEqual(sorted(done), ['a', 'b'])
        ahead.wait()    # nothing in hand

    def test_a_mesh_that_fails_leaves_the_rest(self):
        made = []

        def prepare(mesh, materials=()):
            if mesh['name'] == 'bad':
                raise ValueError('bad mesh')
            made.append(mesh['name'])
        with patch.object(ahead, 'prepare', prepare):
            for name in ('bad', 'good'):
                ahead.take(quad(name))
            ahead.wait()
        self.assertEqual(made, ['good'])
        ahead.prepare({'name': 'empty', 'vertices': [], 'faces': []})

    def test_nothing_made_twice(self):
        scene = self.scene()
        for mesh in scene['meshes']:
            ahead.take(mesh, frozenset(scene['materials']) | {''})
        ahead.wait()
        with patch.object(rdla, 'groupby', side_effect=AssertionError('sorted again')), \
                patch.object(face_tags, 'parts', side_effect=AssertionError('sorted again')):
            self.assertEqual(list(rdla._parts_of(scene['meshes'][2]['face_materials'], frozenset(scene['materials']) | {''})), ['red', 'blue', ''])

    def test_several_hands_work_at_once(self):
        together = threading.Barrier(2, timeout=5)
        with patch.object(ahead, 'prepare', lambda mesh, materials=(): together.wait()), patch.object(ahead, 'HANDS', 2):
            ahead.take(quad('a'))
            ahead.take(quad('b'))
            ahead.wait()
        self.assertFalse(together.broken, 'two meshes in hand at one time')

    def test_the_adapter_is_loaded_once_and_waited_for(self):
        # Told there was none while another thread loaded it, a mesh was smoothed in Python.
        from moonray_modo import simplify
        loads, found = [], []

        def load():
            loads.append(1)
            threading.Event().wait(0.05)
            return 'the adapter'
        with patch.object(simplify, '_LIBRARY', False), patch.object(simplify, '_load', load):
            asking = [threading.Thread(target=lambda: found.append(simplify.library())) for _ in range(6)]
            for thread in asking:
                thread.start()
            for thread in asking:
                thread.join()
        self.assertEqual((len(loads), found), (1, ['the adapter'] * 6))

    def test_the_reading_hands_them_over_and_the_writing_waits(self):
        host = (PACKAGE / 'host.py').read_text(encoding='utf-8')
        self.assertIn("ahead.take(result['meshes'][-1], known_materials)", host)
        self.assertIn('ahead.wait()', (PACKAGE / 'geometry.py').read_text(encoding='utf-8'))


class FacesByMaterial(unittest.TestCase):
    def test_by_runs_as_face_by_face(self):
        lists = (['a', 'a', 'b', 'b', 'a', 'gone', 'c', 'gone', 'gone'], ['a'], [], ['gone', 'a'], ['b', 'a'] * 40 + ['c'] * 7)
        for tags in lists:
            expected = {}
            for index, tag in enumerate(tags):
                expected.setdefault(tag if tag in ('a', 'b', 'c') else '', []).append(index)
            parts = rdla._parts_of(tags, frozenset('abc') | {''})
            self.assertEqual({tag: list(faces) for tag, faces in parts.items()}, expected)
            self.assertEqual(list(parts), list(expected))    # and in the same order


class LookedOverAtRest(unittest.TestCase):
    """The whole scene written after a camera's move was sent alone (render.Renderer._check_moved): what follows the camera
    besides is found then."""

    def renderer(self, text, sent, **more):
        checked = _function('render.py', '_moved_checked', QtCore=SimpleNamespace())
        arguments = (snapshot(1.0),)
        request = {'width': 640}
        state = SimpleNamespace(checker=SimpleNamespace(wait=lambda ms: True, outcome=(text, ''), arguments=arguments, deleteLater=lambda: None),
                                moved_held=dict(request=request, arguments=arguments, text=sent), closed=False, canceled=False, pending=None, writer=None,
                                active=request, follows_camera=False, generation=4, notes=[], begun=[])
        state.kit_note = state.notes.append
        state._begin_pending = lambda: state.begun.append(state.pending)
        state.__dict__.update(more)
        checked(state)
        return state

    def test_the_same_scene_is_left_as_it_is(self):
        state = self.renderer('text', 'text')
        self.assertEqual((state.begun, state.follows_camera, state.moved_held, state.checker), ([], False, None, None))

    def test_another_is_rendered_whole_from_then_on(self):
        state = self.renderer('text whose map followed', 'text')
        self.assertTrue(state.follows_camera)
        self.assertEqual(state.begun, [{'width': 640, 'generation': 5}])
        self.assertEqual(len(state.notes), 1)

    def test_not_under_a_newer_scene(self):
        state = self.renderer('text whose map followed', 'text', pending={'newer': 1})
        self.assertEqual(state.begun, [])
        self.assertTrue(state.follows_camera)


ADAPTER = next((p for p in (ROOT / 'build/modo-bridge/MoonRayGeometry.lx', ROOT / 'kit/MoonRayForModo/bin/MoonRayGeometry.lx') if p.is_file()), None)


def adapters():
    """The adapter built here, where it is, and none: what each is asked must not differ."""
    import ctypes
    held = ctypes.CDLL(str(ADAPTER)) if ADAPTER else None
    return [None] + ([held] if held is not None and hasattr(held, 'MR_kinds') and hasattr(held, 'MR_mark') else [])


class With:
    """rows as with this adapter (None: without any)."""

    def __init__(self, library):
        self.library = library

    def __enter__(self):
        self.held, self.patched = rows.NATIVE, None
        if self.library is None:
            self.patched = patch.object(rows, '_native', lambda: None)
            self.patched.start()
        else:
            rows.adapter(self.library)

    def __exit__(self, *error):
        rows.NATIVE = self.held
        if self.patched is not None:
            self.patched.stop()


class TagsAsNumbers(unittest.TestCase):
    """The names of a mesh's faces' materials, as the few there are and each face's place among them (face_tags)."""

    def lists(self):
        import random
        chance = random.Random(3)
        yield ['red']
        yield ['', 'red', '', 'gone', 'red']
        for count in (7, 900):
            yield [chance.choice(['red', 'blue', 'gone', '', 'also gone', 'größe']) for _ in range(count)]

    def test_what_python_makes_of_the_names(self):
        numbers = {'red': 0.1, 'blue': 0.25, 'gone': -3.0, '': 7.5, 'also gone': 1e30, 'größe': 0.0}
        for library in adapters():
            for tags in self.lists():
                with self.subTest(adapter=library is not None, faces=len(tags)), With(library):
                    names, places = face_tags.run(tags)
                    self.assertEqual(list(names), list(dict.fromkeys(tags)))
                    self.assertEqual([names[at] for at in places], tags)
                    asked = []
                    made = face_tags.each(tags, lambda tag: asked.append(tag) or numbers[tag])
                    self.assertEqual(made.tobytes(), array('f', [numbers[tag] for tag in tags]).tobytes())
                    self.assertEqual(asked, list(names), 'each tag asked once')
                    self.assertEqual(list(face_tags.each(tags, {t: i for i, t in enumerate(numbers)}.__getitem__, 'I')), [list(numbers).index(t) for t in tags])

    def test_faces_by_material(self):
        for library in adapters():
            for known in ({'red', 'blue'}, {'red', ''}, set()):
                for tags in self.lists():
                    expected = {}
                    for face, tag in enumerate(tags):
                        expected.setdefault(tag if tag in known else '', []).append(face)
                    with self.subTest(adapter=library is not None, faces=len(tags), known=sorted(known)), With(library):
                        parts = rdla._parts_of(list(tags), known)
                        self.assertEqual([(tag, list(faces)) for tag, faces in parts.items()], list(expected.items()))
                        if library is not None:
                            self.assertEqual(list(parts.run), [face for faces in expected.values() for face in faces])

    def test_a_reading_makes_the_same_list(self):
        for library in adapters():
            with self.subTest(adapter=library is not None), With(library):
                tags = face_tags.listed(['blue', 'red', 'unused', ''], array('i', [1, 1, 0, 3, 1]))
                self.assertEqual(tags, ['red', 'red', 'blue', '', 'red'])
                self.assertEqual(face_tags.run(tags)[0], ('red', 'blue', ''))
                self.assertEqual(list(face_tags.run(tags)[1]), [0, 0, 1, 2, 0])
                self.assertEqual(face_tags.worn({'face_materials': tags}), {'red', 'blue', ''})

    def test_its_hash_is_the_lists_own(self):
        # Whether the run was known or not, whoever made the list: else a scene read twice would seem changed.
        for library in adapters():
            with self.subTest(adapter=library is not None), With(library):
                read = face_tags.listed(['blue', 'red'], array('i', [1, 1, 0, 1]))
                typed = ['red', 'red', 'blue', 'red']
                self.assertEqual(scene_digest.content(read), scene_digest.content(typed))
                self.assertNotEqual(scene_digest.content(typed), scene_digest.content(['red', 'blue', 'red', 'red']))
                self.assertNotEqual(scene_digest.content(typed), scene_digest.content(['blue', 'blue', 'red', 'blue']))
        many = ['instance %d' % i for i in range(3000)]
        self.assertIsNone(face_tags.digest(many), 'as many names as places: hashed as any list')
        self.assertEqual(scene_digest.content(many), scene_digest.content(list(many)))

    def test_lists_left_behind(self):
        old, new = ['a'] * 10, ['b'] * 10
        face_tags.run(old), face_tags.run(new)
        with patch.object(face_tags, 'FACES_KEPT', 5):
            scene_digest.digest({'meshes': [{'face_materials': new}]})
        self.assertNotIn(id(old), face_tags._held)
        self.assertIs(face_tags._held[id(new)][0], new)


class RunsAsked(unittest.TestCase):
    """What the adapter says of a run of numbers, as Python says it."""

    def test_bounds(self):
        import random
        chance = random.Random(5)
        held = array('f', [chance.uniform(-9, 9) for _ in range(300)])
        for library in adapters():
            with self.subTest(adapter=library is not None), With(library):
                found = rows.bounds(rows.Rows(held, 3, 'x'))
                expected = ([min(held[k::3]) for k in range(3)], [max(held[k::3]) for k in range(3)])
                self.assertEqual(found, expected if library is not None else None)
                self.assertIsNone(rows.bounds([[0.0, 1.0, 2.0]]))
                mesh = quad('a')
                run = dict(mesh, vertices=rows.Rows(array('f', [v for p in mesh['vertices'] for v in p]), 3, 'bounds:%s' % (library is None)))
                for a, b in zip(moonlightipr_detail.extent(run), moonlightipr_detail.extent(mesh)):
                    self.assertAlmostEqual(sum(a) if isinstance(a, list) else a, sum(b) if isinstance(b, list) else b, 5)

    def test_a_number_out_of_range_is_refused(self):
        for library in adapters()[1:]:
            with With(library):
                self.assertIsNone(rows.kinds(array('I', [0, 4]), 4))
                self.assertIsNone(rows.kinds(array('I', [0, 1]), 2, [0, 2]))
                self.assertEqual([list(v) for v in rows.kinds(array('I', [2, 0, 2]), 3, sort=True)], [[2, 0], [0, 1, 0], [0, 2, 3], [0, 2, 1]])

    def test_marks(self):
        for library in adapters():
            with self.subTest(adapter=library is not None), With(library):
                held = array('f', range(37))
                self.assertEqual(rows.mark(held), rows.mark(held.tobytes()))
                self.assertEqual(len(rows.mark(held)), 32)
                other = array('f', held)
                other[36] = 36.5
                self.assertEqual(len({rows.mark(held), rows.mark(other), rows.mark(held[:36]), rows.mark(b''), rows.mark(b'\0'), rows.mark(b'\0\0')}), 6)


class FirstStart(unittest.TestCase):
    """What the first preview asks of the machine, asked as its window opens (first_start)."""

    def setUp(self):
        from moonray_modo import devices, first_start, hardware
        self.devices, self.first_start, self.hardware = devices, first_start, hardware

    def test_once_and_on_a_thread_of_its_own(self):
        asked, done = [], threading.Event()

        def ask(runtime=None):
            asked.append((runtime, threading.current_thread() is threading.main_thread()))
            done.set()
        with patch.object(self.first_start, 'ask', ask), patch.object(self.first_start, '_begun', threading.Lock()):
            self.first_start.ahead('one')
            self.first_start.ahead('two')
            self.assertTrue(done.wait(5))
        self.assertEqual(asked, [('one', False)])
        panel = (PACKAGE / 'panel.py').read_text(encoding='utf-8')
        self.assertIn('first_start.ahead(self.runtime_path())', panel)

    def test_a_question_that_fails_leaves_the_rest(self):
        asked = []

        def fails():
            asked.append('devices')
            raise OSError('no such program')
        with patch.object(self.devices, 'listed', fails), patch.object(self.hardware, 'gpu', lambda: asked.append('gpu')):
            self.first_start.ask()
        self.assertEqual(asked, ['devices', 'gpu'])

    def test_its_modules_are_the_kits(self):
        for name in self.first_start.MODULES:
            self.assertTrue((PACKAGE / (name + '.py')).is_file(), name)

    def test_two_that_ask_at_once_ask_once(self):
        runs, found = [], []

        def run(command, **more):
            runs.append(command[0])
            threading.Event().wait(0.05)
            return SimpleNamespace(returncode=0, stdout=b'NVIDIA GeForce RTX 3090\n')
        with patch.object(self.hardware, '_held', {}), patch.object(self.hardware.subprocess, 'run', run):
            asking = [threading.Thread(target=lambda: found.append(self.hardware.gpu())) for _ in range(4)]
            for thread in asking:
                thread.start()
            for thread in asking:
                thread.join()
        self.assertEqual((runs, found), (['nvidia-smi'], ['RTX 3090'] * 4))
        runs, found = [], []

        def ask():
            runs.append(1)
            threading.Event().wait(0.05)
            return ([], ['card'])
        with patch.object(self.devices, '_listed', [0.0, None]), patch.object(self.devices, '_ask', ask):
            asking = [threading.Thread(target=lambda: found.append(self.devices.listed())) for _ in range(4)]
            for thread in asking:
                thread.start()
            for thread in asking:
                thread.join()
            self.assertEqual((len(runs), found), (1, [([], ['card'])] * 4))
            self.devices.listed(again=True)
        self.assertEqual(len(runs), 2)


if __name__ == '__main__':
    unittest.main()

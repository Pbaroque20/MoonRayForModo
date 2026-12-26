# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A camera drag in XPU2 RT on a heavy scene (the user, 2026-12-14, of the Christmas Tree: "what other ways can we
optimize so that camera drags update even quicker"). Measured in Modo (tools/probe_rhea_drag.py): the drag's first step
held Modo 1.8 s walking a Mesh Light's Prototype (306,176 polygons) for names; a step that moved the camera item itself
wrote the whole scene again, each abandoned by the next, none reaching XPU2 during the drag; and every other step read
every setting from the registry again."""
import ast
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import incremental, native  # noqa: E402

PANEL = ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py'


class NamesSkipGeometry(unittest.TestCase):
    def test_a_mesh_lights_shape_is_not_walked_but_its_prototype_is_named(self):
        faces = [[i, i + 1, i + 2] for i in range(1000)]
        vertices = [[0.0, 0.0, float(i)] for i in range(1002)]
        snapshot = {'camera': {'identity': 'cam'}, 'meshes': [],
                    'lights': [{'identity': 'meshLight018', 'shape': {'vertices': vertices, 'faces': faces, 'matrix': [1.0] * 16,
                                                                      'prototype': 'mesh042', 'prototype_name': 'Lichterkette'}}]}
        walked = []
        names = incremental._names

        def counted(value, found):
            walked.append(1)
            return names(value, found)
        with mock.patch.object(incremental, '_names', counted):
            found = incremental.named_elsewhere(snapshot)
        self.assertIn('meshLight018', found)
        self.assertIn('mesh042', found)
        # The lights' list, its light, the shape and the strings in them: not a call a face or a vertex.
        self.assertLess(len(walked), 20)

    def test_a_list_named_vertices_elsewhere_is_numbers_too(self):
        found = set()
        incremental._names({'vertices': [['looks like a name']], 'other': ['item7|part']}, found)
        self.assertEqual(found, {'item7'})


def live_tick_source():
    tree = ast.parse(PANEL.read_text(encoding='utf-8'))
    node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == '_live_tick')
    return ast.get_source_segment(PANEL.read_text(encoding='utf-8'), node)


class CameraItemAlone(unittest.TestCase):
    """A step that moved the camera item and nothing else (every other part of the scene the same object as the scene
    sent last) goes as the camera's place alone (rdla.camera_delta), as a viewport navigated through the camera does."""
    @staticmethod
    def alone(kept, fast, record=lambda fast, kept: False):
        # Every other part the same, but the entities where only the rendered-through MoonRay camera's own record moved
        # (panel._camera_record_alone; the user's preview through a dwPerspectiveCamera, 2026-12-18).
        text = PANEL.read_text(encoding='utf-8')
        node = next(n for n in ast.parse(text).body if isinstance(n, ast.FunctionDef) and n.name == '_camera_alone')
        namespace = {'_camera_record_alone': record}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(PANEL), 'exec'), namespace)
        return namespace['_camera_alone'](fast, kept)

    def test_the_check_in_the_tick(self):
        source = live_tick_source()
        self.assertIn("if fast is not None and not camera_alone and xdrag:camera_alone=_camera_alone(fast,self._kept_capture)", source)
        # Before the step is marked and its delta made.
        self.assertLess(source.index('if fast is not None and not camera_alone and xdrag:'), source.index('delta=rdla.camera_delta(scene)'))

    def test_camera_moved_alone(self):
        kept = {'camera': {'matrix': [1]}, 'meshes': [1], 'lights': [2]}
        fast = dict(kept, camera={'matrix': [2]})
        self.assertTrue(self.alone(kept, fast))

    def test_meshes_moved_with_it(self):
        kept = {'camera': {'matrix': [1]}, 'meshes': [1], 'lights': [2]}
        fast = dict(kept, camera={'matrix': [2]}, meshes=[1])   # move_only made the meshes again: something under the camera
        self.assertFalse(self.alone(kept, fast))

    def test_a_moonray_camera_item_moved_with_it(self):
        kept = {'camera': {'matrix': [1]}, 'entities': [{'identity': 'cam'}]}
        fast = dict(kept, camera={'matrix': [2]}, entities=[{'identity': 'cam', 'matrix': [2]}])
        self.assertFalse(self.alone(kept, fast))
        self.assertTrue(self.alone(kept, fast, lambda fast, kept: True))    # the one rendered through

    def test_nothing_moved(self):
        kept = {'camera': {'matrix': [1]}}
        self.assertFalse(self.alone(kept, dict(kept)))


class DragPacing(unittest.TestCase):
    """The rest after an update stays LIVE_REST of its lengths through an XPU2 RT drag: at one length, half as many of
    the Christmas Tree's pictures were shown (Modo's thread draws them)."""
    def test_rest(self):
        self.assertIn('LIVE_REST=2.0', PANEL.read_text(encoding='utf-8'))
        self.assertIn('self._live_rest=done+min(LIVE_REST*(done-began),0.2)', live_tick_source())


def qt(values, reads):
    class QSettings:
        def __init__(self, *args):
            pass

        def value(self, key, default=None):
            reads.append(key)
            return values.get(key, default)
    pyside = types.ModuleType('PySide2')
    pyside.QtCore = types.SimpleNamespace(QSettings=QSettings)
    return pyside


class SettingsKeptThroughADrag(unittest.TestCase):
    def setUp(self):
        native.settings_forget()
        native._HELD_AT[0] = None

    def test_kept_a_moment_after_the_mouse_is_let_go(self):
        # The check a released drag reads came 1.5 s after the release (native.SETTINGS_AFTER_DRAG).
        reads = []
        state = {'held': True}
        interaction = types.SimpleNamespace(dragging=lambda: state['held'])
        with mock.patch.dict(sys.modules, {'PySide2': qt({'k': 'v'}, reads), 'moonray_modo.interaction': interaction}):
            clock = [100.0]
            with mock.patch('time.monotonic', lambda: clock[0]):
                native.settings_value('k')
                clock[0] += 0.7
                native.settings_value('k')          # held past the moment: kept, and seen held now
                state['held'] = False
                clock[0] += 1.5
                native.settings_value('k')          # let go 1.5 s ago: kept
                clock[0] += native.SETTINGS_AFTER_DRAG
                native.settings_value('k')          # long after: read again
        self.assertEqual(len(reads), 2)

    def read_twice(self, held, after):
        reads = []
        interaction = types.SimpleNamespace(dragging=lambda: held)
        with mock.patch.dict(sys.modules, {'PySide2': qt({'k': 'v'}, reads), 'moonray_modo.interaction': interaction}):
            clock = [100.0]
            with mock.patch('time.monotonic', lambda: clock[0]):
                native.settings_value('k')
                clock[0] += after
                native.settings_value('k')
        return len(reads)

    def test_kept_past_the_moment_while_the_mouse_is_held(self):
        self.assertEqual(self.read_twice(True, native.SETTINGS_FRESH + 0.3), 1)

    def test_read_again_after_the_moment_otherwise(self):
        self.assertEqual(self.read_twice(False, native.SETTINGS_FRESH + 0.3), 2)

    def test_read_again_after_a_long_hold(self):
        self.assertEqual(self.read_twice(True, native.SETTINGS_DRAG_FRESH + 0.1), 2)

    def test_a_write_through_the_kit_is_seen_mid_drag(self):
        reads, values = [], {'k': 'one'}
        interaction = types.SimpleNamespace(dragging=lambda: True)
        with mock.patch.dict(sys.modules, {'PySide2': qt(values, reads), 'moonray_modo.interaction': interaction}):
            native.settings_value('k')
            values['k'] = 'two'
            native.settings_forget('k')
            self.assertEqual(native.settings_value('k'), 'two')


def persistent_module():
    """persistent, with the stand-in for Qt test_bucket_settings gives it outside Modo."""
    from test_bucket_settings import persistent_session
    # (Loaded under the stand-in and let go of after: its functions' own globals are the module's.)
    found = persistent_session().__init__.__globals__
    return types.SimpleNamespace(supported=found['supported'], _SUPPORTED=found['_SUPPORTED'], hashlib=found['hashlib'])


class RuntimeHashedOnce(unittest.TestCase):
    """persistent.supported hashes moonray.exe once for the files as they stand, not at every submit."""
    def runtime(self, folder, exe=b'moonray'):
        import hashlib
        import json
        (folder / 'moonray.exe').write_bytes(exe)
        (folder / 'modo-session.json').write_text(json.dumps({'protocol': 1, 'executable_sha256': hashlib.sha256(b'moonray').hexdigest()}))

    def test_hashed_once_then_again_when_the_runtime_changes(self):
        import hashlib
        import os
        import tempfile
        persistent = persistent_module()
        with tempfile.TemporaryDirectory() as held:
            folder = Path(held)
            self.runtime(folder)
            hashed = []
            real = hashlib.sha256

            def counted(data=b''):
                hashed.append(1)
                return real(data)
            persistent._SUPPORTED.clear()
            with mock.patch.object(persistent.hashlib, 'sha256', counted):
                self.assertTrue(persistent.supported(folder))
                self.assertTrue(persistent.supported(folder))
                self.assertEqual(len(hashed), 1)
                # Another moonray.exe (another size and time): hashed again, on a thread and within seconds (disk_work.known),
                # and found not to be the one named.
                from moonray_modo import disk_work
                (folder / 'moonray.exe').write_bytes(b'another moonray')
                stat = (folder / 'moonray.exe').stat()
                os.utime(folder / 'moonray.exe', ns=(stat.st_atime_ns, stat.st_mtime_ns + 10**9))
                with mock.patch.object(disk_work, 'FRESH', 0.0):
                    persistent.supported(folder)
                self.assertTrue(disk_work.settled())
                self.assertFalse(persistent.supported(folder))
                self.assertEqual(len(hashed), 2)

    def test_no_runtime(self):
        persistent = persistent_module()
        self.assertFalse(persistent.supported(None))
        self.assertFalse(persistent.supported(ROOT / 'no such runtime'))


if __name__ == '__main__':
    unittest.main()

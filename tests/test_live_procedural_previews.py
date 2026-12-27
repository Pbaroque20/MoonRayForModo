# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The graph editor's Modo procedural nodes show their picture at once while a value is dragged (the user, 2026-12-03:
"graph editor procedurals to update in realtime on drag"): node_previews.live draws it from the node's values with
modo_procedural_preview.dll (the patterns every engine draws, modo_patterns.h); MoonRay's render follows once the edits
pause. Against MoonRay's renders of all 157 kinds the live pictures were within 2 of 255 on average (scratchpad
live_check.py). Run outside Modo; skipped where the library is not built (tools/build_procedural_preview.py)."""
import sys
import time
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for _m in ('lx', 'lxu', 'lxifc', 'modo'):
    sys.modules.setdefault(_m, types.ModuleType(_m))
# node_previews draws with Qt; what is tried here needs none of it.
qt, qtcore, qtgui = types.ModuleType('PySide2'), types.ModuleType('PySide2.QtCore'), types.ModuleType('PySide2.QtGui')


class _QObject:
    pass


qtcore.QObject = qtcore.QRunnable = _QObject
qtcore.Signal = lambda *a, **k: None
qtcore.Slot = lambda *a, **k: (lambda f: f)
qt.QtCore, qt.QtGui = qtcore, qtgui
_shiboken = types.ModuleType('shiboken2')
_shiboken.isValid = lambda o: True
_standins = [_name for _name, _module in (('PySide2', qt), ('PySide2.QtCore', qtcore), ('PySide2.QtGui', qtgui), ('shiboken2', _shiboken))
             if sys.modules.setdefault(_name, _module) is _module]
from moonray_modo import node_defaults, node_previews, nodes  # noqa: E402
# Taken away again: the tests loaded after this one that ask whether there is a Qt found this one, and could not be loaded.
for _name in _standins:
    del sys.modules[_name]


def graph_of(kind, **values):
    params = dict(node_defaults.parameters(kind), **values)
    return {'version': 1, 'root': 'm', 'nodes': {'p': {'type': kind, 'parameters': params, 'inputs': {}},
                                                 'm': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'albedo': 'p'}}}}


def picture(source):
    graph = nodes.effective(source)
    record = node_previews.live_record(graph, 'p', node_previews.frame(source, graph, 'p'))
    return record, node_previews.live_picture(record)


@unittest.skipUnless(node_previews.library() is not None, 'modo_procedural_preview.dll is not built')
class LiveProceduralPreviews(unittest.TestCase):
    def test_a_procedural_has_a_live_picture(self):
        record, pixels = picture(graph_of('modo_procedural_checker'))
        self.assertIsNotNone(record)
        self.assertEqual(len(pixels), node_previews.SIZE * node_previews.SIZE * 3)
        self.assertGreater(max(pixels) - min(pixels), 200)    # a checker of black and white

    def test_a_value_changes_the_picture(self):
        _, before = picture(graph_of('modo_procedural_Organic_Cellular'))
        _, after = picture(graph_of('modo_procedural_Organic_Cellular', Seed=7))
        self.assertNotEqual(before, after)

    def test_a_process_shows_its_curve_over_the_ramp(self):
        _, pixels = picture(graph_of('modo_procedural_Waveforms_Ramp'))
        row = [pixels[3 * x] for x in range(node_previews.SIZE)]
        self.assertLess(row[0], row[-1])   # black to white, left to right

    def test_a_node_fed_by_another_is_left_to_moonray(self):
        source = graph_of('modo_procedural_Waveforms_Ramp')
        source['nodes']['n'] = {'type': 'modo_procedural_noise', 'parameters': node_defaults.parameters('modo_procedural_noise'), 'inputs': {}}
        source['nodes']['p']['inputs']['input'] = 'n'
        graph = nodes.effective(source)
        self.assertIsNone(node_previews.live_record(graph, 'p', node_previews.frame(source, graph, 'p')))

    def test_it_is_quick_enough_to_follow_a_drag(self):
        source = graph_of('modo_procedural_Organic_Cellular')
        graph = nodes.effective(source)
        record = node_previews.live_record(graph, 'p', node_previews.frame(source, graph, 'p'))
        began = time.perf_counter()
        node_previews.live_picture(record)
        self.assertLess(time.perf_counter() - began, 0.1)


if __name__ == '__main__':
    unittest.main()

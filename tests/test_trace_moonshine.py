# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The wiring trace's MoonShine group (tools/soak/trace_properties.py moonshine_group): a link the graph editor allows,
traced through every engine's scene outside Modo. A Checker linked into DwaBaseMaterial's albedo reaches all three
engines; XPU2's numbered names (DwaMixMaterial's material0...) are counted as read."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools/soak'))
import trace_properties as trace  # noqa: E402


def graph(linked):
    nodes = {'out': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'albedo': 'chk'} if linked else {}},
             'chk': {'type': 'checker', 'parameters': {}, 'inputs': {}}}
    return {'version': 1, 'root': 'out', 'nodes': nodes}


class MoonShineTrace(unittest.TestCase):
    def test_a_linked_checker_reaches_every_engine(self):
        from moonray_modo import nodes, scene_settings
        nodes.validate(graph(True))
        values = scene_settings.complete({})
        values['preview_buffer'] = 'beauty'
        first = trace.engines(trace.graph_scene(graph(False), values), values)
        now = trace.engines(trace.graph_scene(graph(True), values), values)
        for route, made in now.items():
            self.assertFalse(isinstance(made, str) and made.startswith('error:'), (route, made))
        row = trace.judge_routes(first, now, trace.xpu2_names())
        self.assertEqual(row['result'], 'all engines', row)

    @unittest.skipUnless((trace.RUNTIME / 'oiiotool.exe').is_file() and (trace.RUNTIME / 'moonray.exe').is_file(), 'needs the kit runtime')
    def test_an_input_without_a_channel_is_shown_at_its_average(self):
        # A checker wired into the fuzz (no per-pixel channel in MoonLightIPR): baked, its average is the fuzz.
        from moonray_modo import scene_settings
        values = scene_settings.complete({})
        values['preview_buffer'] = 'beauty'

        def made(linked):
            nodes = {'out': {'type': 'DwaBaseMaterial', 'parameters': {'show_fuzz': True}, 'inputs': {'fuzz': 'chk'} if linked else {}},
                     'chk': {'type': 'checker', 'parameters': {}, 'inputs': {}}}
            return trace.engines(trace.graph_scene({'version': 1, 'root': 'out', 'nodes': nodes}, values), values)['moonlightipr']
        self.assertNotEqual(made(False), made(True))

    @unittest.skipUnless((trace.RUNTIME / 'moonray.exe').is_file(), 'needs the kit runtime')
    def test_a_normal_map_switch_and_a_baked_normal_map(self):
        # A Switch Normal Map followed to its choice, and a Normal Map node reading a checker (baked as MoonRay draws it).
        from moonray_modo import scene_settings
        values = scene_settings.complete({})
        values['preview_buffer'] = 'beauty'

        def made(linked):
            nodes = {'out': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'input_normal': 'sw'}},
                     'sw': {'type': 'SwitchNormalMap', 'parameters': {'choice': 2}, 'inputs': {'input2': 'nm'} if linked else {}},
                     'nm': {'type': 'normalmap', 'parameters': {}, 'inputs': {'in': 'chk'}},
                     'chk': {'type': 'checker', 'parameters': {}, 'inputs': {}}}
            return trace.engines(trace.graph_scene({'version': 1, 'root': 'out', 'nodes': nodes}, values), values)['moonlightipr']
        self.assertNotEqual(made(False), made(True))

    def test_numbered_names_count_as_read(self):
        self.assertIn('material5', trace.xpu2_names())


if __name__ == '__main__':
    unittest.main()

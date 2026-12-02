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

    def test_numbered_names_count_as_read(self):
        self.assertIn('material5', trace.xpu2_names())


if __name__ == '__main__':
    unittest.main()

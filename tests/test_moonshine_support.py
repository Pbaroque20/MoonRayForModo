# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The MoonShine graph editor's View > Show Support For (the approved design: a mark per node and input per engine, from
the wiring audit's table shipped in the kit; the graph never changes): moonshine_support reads the table that
tools/soak/make_moonshine_support.py makes from the audit. No Modo, no Qt."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tools/soak'))
from moonray_modo import map_library, moonshine_support  # noqa: E402
import make_moonshine_support  # noqa: E402


class Support(unittest.TestCase):
    def test_table_is_shipped_and_read(self):
        table = moonshine_support.table()
        self.assertTrue(table['nodes'] or table['inputs'])
        for kind, engines in table['nodes'].items():
            for engine, (state, _) in engines.items():
                self.assertIn(engine, dict(moonshine_support.ENGINES))
                self.assertIn(state, ('not shown', 'falls back'))

    def test_drawn_everywhere_is_blank(self):
        self.assertEqual(moonshine_support.node('no_such_node', 'moonlightipr'), ('', ''))
        self.assertEqual(moonshine_support.port('DwaBaseMaterial', 'no_such_input', 'xpu2'), ('', ''))

    def test_built_from_the_audit(self):
        entries = [
            {'key': 'input Foo.bar', 'reached': {'moonray': True, 'xpu2': True, 'moonlightipr': False}, 'result': 'only moonray, xpu2'},
            {'key': 'source NewMap', 'reached': {'moonray': True, 'xpu2': False, 'moonlightipr': False},
             'result': 'only moonray (XPU2 lacks NewMap)'},
            {'key': 'input Foo.all', 'reached': {'moonray': True, 'xpu2': True, 'moonlightipr': True}, 'result': 'all engines'},
            {'key': 'source modo_environment', 'reached': {}, 'result': 'DEAD'},
        ]
        table = make_moonshine_support.build(entries)
        self.assertEqual(table['inputs'], {'Foo': {'bar': {'moonlightipr': ['not shown', '']}}})
        self.assertEqual(table['nodes']['NewMap']['xpu2'][0], 'falls back')
        self.assertNotIn('modo_environment', table['nodes'])

    def test_nodes_xpu2_has_taken_on_since_the_audit_are_not_marked(self):
        for kind in ('ProjectTriplanarMap', 'ProjectTriplanarNormalMap', 'ProjectCameraMap'):
            entries = [{'key': 'source ' + kind, 'reached': {'moonray': True, 'xpu2': False, 'moonlightipr': False},
                        'result': 'only moonray (XPU2 lacks %s)' % kind}]
            self.assertEqual(list(make_moonshine_support.build(entries)['nodes'][kind]), ['moonlightipr'])
            self.assertEqual(moonshine_support.node(kind, 'xpu2'), ('', ''))

    def test_what_xpu2_has_no_shader_for_is_marked_whatever_the_audit_says(self):
        # (OpenVdbMap, 2026-12-29: the audit took it for drawn, and a scene with one went to MoonRay XPU.)
        entries = [{'key': 'source ' + kind, 'reached': {'moonray': True, 'xpu2': True, 'moonlightipr': False}, 'result': 'only moonray, xpu2'}
                   for kind in ('OpenVdbMap', 'NormalDisplacement', 'UsdPrimvarReader_float', 'ImageMap', 'DwaBaseMaterial')]
        marked = [kind for kind, engines in make_moonshine_support.build(entries)['nodes'].items() if 'xpu2' in engines]
        self.assertEqual(marked, ['OpenVdbMap'])
        # The table the kit has says the same of every node of MoonRay's library.
        for kind in map_library.catalog():
            self.assertEqual(moonshine_support.node(kind, 'xpu2')[0], 'falls back' if make_moonshine_support.lacking(kind) else '', kind)

    def test_words(self):
        self.assertIn('does not draw this input', moonshine_support.words('not shown', '', 'moonlightipr', 'input'))
        self.assertIn('MoonRay', moonshine_support.words('falls back', '', 'xpu2', 'node'))

    def test_a_node_drawn_through_its_inputs_is_not_marked(self):
        """The Bump node (the user, 2026-12-06): with nothing wired it draws nothing in any engine, so its mark as a source
        alone said MoonLightIPR did not draw it; its height (and a Modo Texture's normal beneath it) reach MoonLightIPR."""
        entries = [{'key': 'source bump', 'reached': {'moonray': True, 'xpu2': True, 'moonlightipr': False}, 'result': ''},
                   {'key': 'input bump.height', 'reached': {'moonray': True, 'xpu2': True, 'moonlightipr': True}, 'result': ''},
                   {'key': 'input bump.normal', 'reached': {'moonray': True, 'xpu2': True, 'moonlightipr': False}, 'result': ''},
                   {'key': 'source lonely', 'reached': {'moonray': True, 'xpu2': True, 'moonlightipr': False}, 'result': ''}]
        table = make_moonshine_support.build(entries)
        self.assertNotIn('bump', table['nodes'])
        self.assertIn('lonely', table['nodes'])          # no input of its own reaches MoonLightIPR: still marked
        self.assertIn('Modo Texture', table['inputs']['bump']['normal']['moonlightipr'][1])
        shipped = moonshine_support.table()
        self.assertNotIn('bump', shipped['nodes'])

    def test_editor_has_the_view(self):
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/node_editor.py').read_text(encoding='utf-8')
        self.assertIn("view_menu.addMenu('Show Support For')", source)
        self.assertIn('moonshine_support.port(kind,key,engine)', source)


if __name__ == '__main__':
    unittest.main()

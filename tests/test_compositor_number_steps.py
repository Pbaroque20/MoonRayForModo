# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What a drag on a number of the compositor's settings moves it by (compositor.number_step), and a Shift-drag on a colour that
is over white. The dragging itself needs Qt: tools/check_compositor_scrub.py. No Modo."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import compositor  # noqa: E402
from moonray_modo.parameter_state import brightened, kept_colour, shown_colour  # noqa: E402

NUMBERS = {(kind, key): spec for kind, node in compositor.NODES.items() for key, spec in node['parameters'].items() if spec[0] == 'number'}


class Steps(unittest.TestCase):
    def test_a_hundredth_as_in_the_graph_editor_unless_said_otherwise(self):
        self.assertEqual(compositor.number_step('grade', 'exposure'), (0.01, 3))
        self.assertEqual(compositor.number_step('levels', 'black'), (0.01, 3))
        self.assertEqual(compositor.number_step('blur', 'radius'), (0.1, 3))

    def test_those_said_otherwise_are_numbers_the_nodes_have(self):
        for held in list(compositor.STEPS) + list(compositor.WHOLE):
            self.assertIn(held, NUMBERS)
        self.assertFalse(set(compositor.STEPS) & compositor.WHOLE)

    def test_a_tenth_of_a_step_can_be_seen(self):
        for held in NUMBERS:
            step, decimals = compositor.number_step(*held)
            if held not in compositor.WHOLE:
                self.assertAlmostEqual(round(step / 10, decimals), step / 10, 9, held)

    def test_a_drag_of_a_hand_goes_somewhere_and_not_past_the_ends_at_once(self):
        # Four pixels a step (scrub_field): what 200 pixels change is something, and what 8 change is not the whole range.
        for held, spec in NUMBERS.items():
            step, _ = compositor.number_step(*held)
            self.assertLessEqual(2 * step, spec[3] - spec[2], held)
            self.assertGreaterEqual(50 * step, min(0.05, spec[3] - spec[2]), held)

    def test_whole_numbers_begin_and_end_on_whole_ones(self):
        for held in compositor.WHOLE:
            for value in NUMBERS[held][1:4]:
                self.assertEqual(value, int(value), held)

    def test_whole_numbers_are_those_the_program_rounds(self):
        # Half a step either way is no other picture.
        files = {'beauty': 'beauty.pfm'}
        for kind, key in sorted(compositor.WHOLE - {('note', 'probe_x'), ('note', 'probe_y')}):
            def plan(value):
                graph = {'nodes': {'in': {'type': 'input', 'parameters': {'buffer': 'beauty'}},
                                   'at': {'type': kind, 'parameters': {key: value}, 'inputs': {'image': 'in'}},
                                   'out': {'type': 'output', 'inputs': {'image': 'at'}}}, 'root': 'out'}
                return compositor.program_plan(graph, files, {'beauty': 'beauty'})
            self.assertEqual(plan(3.0), plan(3.25), (kind, key))
            self.assertNotEqual(plan(3.0), plan(4.0), (kind, key))


class OverWhite(unittest.TestCase):
    def test_goes_no_higher_and_comes_down_from_where_it_was(self):
        tint = [shown_colour(1.5), 1.0, 0.5]
        self.assertEqual(brightened(tint, 100)[:2], [tint[0], 1.0])
        self.assertAlmostEqual(brightened(tint, -20)[0], tint[0] - 0.1)
        self.assertAlmostEqual(kept_colour(brightened(tint, 0)[0]), 1.5)


if __name__ == '__main__':
    unittest.main()

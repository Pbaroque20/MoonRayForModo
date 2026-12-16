# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A renderer told to quit is ended outright after a grace period only if it is still that run (overdue). The kit keeps
one QProcess for a session and starts it again for the next run: a scene switch (the safeguard) started MoonLightIPR
afresh at once, and the last run's deadline ended the new one 5 s in, as "MoonLightIPR exited (0x0000F291)" (the user's
Cobra, 2026-12-16). MoonRay's and XPU2's session (persistent.py) take the same rule."""
import ast
import types
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python/moonray_modo'
NOT_RUNNING, RUNNING = 0, 2


def overdue():
    """overdue from moonlightipr_session.py, run with a stand-in QtCore."""
    tree = ast.parse((KIT / 'moonlightipr_session.py').read_text(encoding='utf-8'))
    found = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'overdue')
    scope = {'QtCore': types.SimpleNamespace(QProcess=types.SimpleNamespace(NotRunning=NOT_RUNNING))}
    exec(compile(ast.Module(body=[found], type_ignores=[]), 'moonlightipr_session.py', 'exec'), scope)
    return scope['overdue']


class Process:
    def __init__(self, pid, state=RUNNING):
        self.pid, self.running, self.killed = pid, state, False

    def state(self):
        return self.running

    def processId(self):
        return self.pid

    def kill(self):
        self.killed = True


class Overdue(unittest.TestCase):
    def test_the_run_told_to_quit_is_ended(self):
        process = Process(100)
        overdue()(process, 100)
        self.assertTrue(process.killed)

    def test_a_new_run_of_the_same_process_is_spared(self):
        # The old run quit; the safeguard started the next at once, in the same QProcess.
        process = Process(200)
        overdue()(process, 100)
        self.assertFalse(process.killed)

    def test_a_process_that_has_quit_is_left_alone(self):
        process = Process(100, NOT_RUNNING)
        overdue()(process, 100)
        self.assertFalse(process.killed)

    def test_both_sessions_take_the_rule(self):
        for name in ('moonlightipr_session.py', 'persistent.py'):
            text = (KIT / name).read_text(encoding='utf-8')
            self.assertIn('overdue(process', text, name)
            self.assertNotIn('lambda: process.kill() if process.state()', text, name)
            self.assertNotIn('lambda:process.kill() if process.state()', text, name)


if __name__ == '__main__':
    unittest.main()

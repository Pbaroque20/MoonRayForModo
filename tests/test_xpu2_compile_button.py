# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Compile XPU2 Shaders: pressed, the button and the state say Compiling, however soon the compile is over. No Modo."""
import ast
import importlib.util
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo'


def load():
    lx = types.ModuleType('lx')
    lx.bless = lambda *args: None
    lxu = types.ModuleType('lxu')
    command = types.ModuleType('lxu.command')
    command.BasicCommand = object
    lxu.command = command
    lxifc = types.ModuleType('lxifc')
    lxifc.Notifier = object
    with patch.dict(sys.modules, {'lx': lx, 'lxu': lxu, 'lxu.command': command, 'lxifc': lxifc}):
        spec = importlib.util.spec_from_file_location('moonray_xpu2_under_test', ROOT / 'lxserv/moonray_xpu2.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


class CompileButton(unittest.TestCase):
    def setUp(self):
        self.module = load()
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        native = types.ModuleType('moonray_modo.native')
        native.xpu2_shaders_log = lambda: Path(self.folder.name) / 'xpu2-shaders.log'
        native.xpu2_shaders_state = lambda: ('stale', 'new programs')
        package = types.ModuleType('moonray_modo')
        package.native = native
        patcher = patch.dict(sys.modules, {'moonray_modo': package, 'moonray_modo.native': native})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_button_says_what_it_is_doing(self):
        self.assertEqual(self.module.button_name('Out of date (new programs)'), 'Compile XPU2 Shaders')
        self.assertEqual(self.module.button_name('Not compiled'), 'Compile XPU2 Shaders')
        self.assertEqual(self.module.button_name('Compiling 40%'), 'Compiling XPU2 Shaders...')
        self.assertEqual(self.module.button_name(self.module.UP_TO_DATE), 'Re-compile XPU2 Shaders')

    def test_out_of_date_until_pressed(self):
        self.assertTrue(self.module.state().startswith('Out of date'))

    def test_the_controls_follow_the_notifier_as_modo_asks_python_commands(self):
        for command in (self.module.CompileShaders, self.module.ShaderState):
            self.assertTrue(issubclass(command, self.module.Followed))
            self.assertEqual(command.WATCHED, ((self.module.NOTIFIER, ''),))
        self.assertIn('cmd_NotifyAddClient', vars(self.module.Followed))
        self.assertIn('cmd_NotifyRemoveClient', vars(self.module.Followed))

    def test_no_command_relies_on_what_modo_never_asks(self):
        for server in (ROOT / 'lxserv').glob('*.py'):
            tree = ast.parse(server.read_text(encoding='utf-8'))
            for held in ast.walk(tree):
                if isinstance(held, ast.ClassDef):
                    names = {step.name for step in held.body if isinstance(step, ast.FunctionDef)}
                    if 'basic_Notifier' in names:
                        self.assertTrue(names & {'arg_UIValueHints', 'cmd_NotifyAddClient'}, (server.name, held.name))

    def test_a_compile_over_at_once_still_says_compiling_for_a_moment(self):
        self.module._pressed[0] = time.monotonic()
        self.assertEqual(self.module.state(), 'Compiling 0%')
        self.module._pressed[0] = time.monotonic() - self.module.SHOWN_AT_LEAST - 1
        self.assertTrue(self.module.state().startswith('Out of date'))

    def test_a_finished_compiles_number_taken_by_another_program_is_not_a_compile(self):
        # The last compile's number given by Windows to a system task: no Compiling 0% (2026-11-26), and the file let go.
        import os
        pid = Path(self.folder.name) / 'xpu2-shaders.pid'
        pid.write_text(str(os.getpid()))  # this Python: running, but not XPU2's executable
        self.assertFalse(self.module._running(os.getpid()))
        self.assertTrue(self.module.state().startswith('Out of date'))
        self.assertFalse(pid.exists())

    def test_the_compiler_is_known_by_its_executable(self):
        self.assertTrue(self.module._is_compiler(r'C:\Kits\MoonRayForModo\runtime-xpu2\moonray_xpu2.exe'))
        self.assertTrue(self.module._is_compiler(r'C:\Kits\MoonRayForModo\runtime-xpu2\MOONRAY_XPU2.EXE'))
        self.assertFalse(self.module._is_compiler(r'C:\Windows\System32\taskhostw.exe'))
        self.assertFalse(self.module._is_compiler(''))


if __name__ == '__main__':
    unittest.main()

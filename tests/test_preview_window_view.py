# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The preview's window gets its preview back where another view was put in it (moonray.open, 2026-12-26): Use Graph Editor in
Current Viewport did, with that window current, and Modo kept it in its layout; every moonray.page after it said "Failed".
The commands are run as written, over stand-ins for Modo's; seen in Modo itself with tools/probe_gui_page_open.py."""
import ast
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/lxserv/moonray_commands.py'


def command(name, lx):
    tree = ast.parse(SOURCE.read_text(encoding='utf-8'))
    held = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == name)
    held.body = [node for node in held.body if isinstance(node, ast.FunctionDef) and node.name == 'basic_Execute']
    held.bases = []
    space = {'lx': lx, 'modo': None}
    exec(compile(ast.Module(body=[held], type_ignores=[]), str(SOURCE), 'exec'), space)
    return space[name]()


class Modo:
    """Its window, holding the preview or another view; what it is asked."""
    def __init__(self, held):
        self.held, self.open, self.current, self.asked, self.panels = held, False, 'the 3D view', [], []
        self.lx = SimpleNamespace(eval=self.eval, service=SimpleNamespace(Platform=lambda: SimpleNamespace(IsHeadless=lambda: False)))

    def show(self, visible):
        self.panels = [SimpleNamespace(isVisible=lambda: visible, ran=[], run=lambda page: self.panels[-1].ran.append(page))] if self.held == 'preview' else []

    def eval(self, line):
        self.asked.append(line)
        if line.startswith('layout.createOrClose MoonRayForModoWindow MoonRayForModoLayout'):
            now = line.split()[3] == 'true'
            if now and not self.open:
                self.current = 'the window'
                self.show(True)
            elif not now:
                self.panels = []
            self.open = now
        elif line == 'viewport.restore base.MoonRayForModoViewport false customview':
            assert self.current == 'the window', 'the preview put in ' + self.current
            self.held = 'preview'
            self.show(False)
        elif line == 'moonray.open':
            command('OpenPreview', self.lx).basic_Execute(None, 0)

    def run(self, name, *words):
        panel = SimpleNamespace(live_panels=lambda: list(self.panels), Panel=None)
        tools = SimpleNamespace(WINDOW_PAGES=('preview', 'log'))
        with patch.dict('sys.modules', {'moonray_modo': SimpleNamespace(panel=panel, panel_tools=tools), 'moonray_modo.panel': panel,
                                        'moonray_modo.panel_tools': tools, 'PySide2': SimpleNamespace(QtWidgets=None)}):
            made = command(name, self.lx)
            made.dyna_String = lambda index: words[index]
            made.basic_Execute(None, 0)


class PreviewWindow(unittest.TestCase):
    def test_a_window_with_its_preview_is_only_opened(self):
        modo = Modo('preview')
        modo.run('OpenPreview')
        self.assertEqual([line.split()[3] for line in modo.asked], ['true'])
        modo.run('OpenPreview')
        self.assertEqual(len(modo.asked), 2, 'one that is open keeps its preview, which may be rendering')

    def test_one_with_the_graph_in_it_gets_its_preview_back(self):
        for already in (False, True):
            modo = Modo('graph')
            modo.open = already     # restored with Modo's layout as it started, the 3D view clicked since
            modo.run('OpenPreview')
            self.assertEqual((modo.held, modo.open, len(modo.panels)), ('preview', True, 1), already)

    def test_the_menu_works_in_the_same_moment(self):
        modo = Modo('graph')
        modo.run('PreviewPage', 'log')
        self.assertEqual(modo.panels[-1].ran, ['log'])


if __name__ == '__main__':
    unittest.main()

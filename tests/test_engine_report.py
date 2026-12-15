# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Engine reports (engine_report.py; the user, 2026-12-14: "an engine report module that will send the render
log/terminal logs and the reason for the render failure. it should go to issues tracker in the repo"): the report made
from the reason, the setup and the logs, the artist's names taken out of it, and the repository's new-issue page opened
with it, short enough for GitHub to take."""
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import engine_report  # noqa: E402

PANEL = ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py'
TOOLS = ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel_tools.py'
HOME = r'C:\Users\Dana Example'


def redact(text):
    return engine_report.redact(text, home=HOME, user='Dana Example', computer='DANA-PC')


def query(url):
    return urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)


class Redact(unittest.TestCase):
    def test_home_folder_in_every_form(self):
        for form in (r'C:\Users\Dana Example\scene.lxo', 'C:/Users/Dana Example/scene.lxo', 'c:\\\\Users\\\\Dana Example\\\\scene.lxo',
                     r'C:\USERS\DANA EXAMPLE\scene.lxo', r'C:\Users\DANAEX~1\scene.lxo'):
            out = redact('opened ' + form)
            self.assertNotIn('Dana', out, form)
            self.assertNotIn('DANA', out, form)
            self.assertIn('%USERPROFILE%', out, form)
            self.assertTrue(out.endswith('scene.lxo'), form)

    def test_user_computer_email_and_keys(self):
        out = redact('Dana Example on DANA-PC wrote dana@example.com; token=abc123 ghp_' + 'a' * 36 + ' password: "hunter 2"')
        for gone in ('Dana', 'DANA-PC', 'dana@example.com', 'abc123', 'ghp_', 'hunter'):
            self.assertNotIn(gone, out)
        for mark in ('<user>', '<computer>', '<email>', 'token=<hidden>', 'password: <hidden>'):
            self.assertIn(mark, out)

    def test_a_name_inside_a_word_is_left(self):
        self.assertEqual(engine_report.redact('Anaconda Dan', home='', user='Dan', computer=''), 'Anaconda <user>')

    def test_short_names_are_left(self):
        # A user name of a letter or two would take letters out of every word.
        self.assertEqual(engine_report.redact('a b c', home='', user='a', computer='b'), 'a b c')


class Logs(unittest.TestCase):
    def test_terminal_without_the_packets(self):
        entries = [(1, 0, 'out', 'MoonRay XPU2', '@@MODO_TILES 1 432 576'),
                   (2, 0, 'out', 'MoonRay XPU2', 'MoonRay XPU2: @@MODO_SESSION APPLIED 1'),
                   (3, 0, 'err', 'MoonRay XPU2', 'Invalid volume quality')]
        text = engine_report.terminal_text(entries)
        self.assertNotIn('@@', text)
        self.assertIn('err    MoonRay XPU2: Invalid volume quality', text)

    def test_last_lines(self):
        log = '\n'.join('line %d' % i for i in range(1000))
        self.assertEqual(engine_report.last_lines(log, 3), 'line 997\nline 998\nline 999')


class Compose(unittest.TestCase):
    def report(self, lines=engine_report.LOG_LINES):
        return engine_report.compose('XPU2 left this scene to MoonRay XPU: Invalid volume quality', 'dragging the camera',
                                     [('MoonRay for Modo', '0.6.3.4 (build 1)')], 'render ```log```', 'terminal', lines)

    def test_sections(self):
        text = self.report()
        for heading in ('### What happened', '### What I was doing', '### Setup', '### Render Log', '### MoonRay Terminal'):
            self.assertIn(heading, text)
        self.assertIn('- **MoonRay for Modo:** 0.6.3.4 (build 1)', text)
        # A log with a fence of its own inside a longer fence.
        self.assertIn('````text\nrender ```log```\n````', text)

    def test_nothing_failed(self):
        self.assertIn('(no failure recorded: reported by hand)', engine_report.compose('', '', [], '', ''))


class IssueLink(unittest.TestCase):
    rows = [('MoonRay for Modo', '0.6.3.4 (build 1)'), ('Graphics card', 'RTX 3090')]

    def test_opens_the_repositorys_new_issue_page_with_title_and_body_alone(self):
        url, cut = engine_report.issue_link('[Engine report] XPU2: x', 'reason', 'doing', self.rows, 'log', 'terminal', 'r.md')
        self.assertTrue(url.startswith('https://github.com/Pbaroque20/MoonRayForModo/issues/new?'))
        found = query(url)
        self.assertEqual(sorted(found), ['body', 'title'])  # no labels or template: GitHub 404s a visitor without the right
        self.assertEqual(found['title'], ['[Engine report] XPU2: x'])
        self.assertIn('reason', found['body'][0])
        self.assertFalse(cut)

    def test_long_logs_are_cut_to_fit(self):
        log = '\n'.join('MoonRay XPU2: a long line of the log, number %d, with some words in it' % i for i in range(5000))
        url, cut = engine_report.issue_link('t', 'reason', 'doing', self.rows, log, log, 'engine-report-1.md')
        self.assertLessEqual(len(url), engine_report.URL_MOST)
        self.assertTrue(cut)
        body = query(url)['body'][0]
        self.assertIn('engine-report-1.md', body)          # where the full report is
        self.assertIn('number 4999', body)                 # the logs' last lines kept
        self.assertIn('reason', body)

    def test_a_reason_pages_long_still_fits(self):
        url, cut = engine_report.issue_link('t', 'é' * 20000, 'doing', self.rows, 'log', 'log', 'r.md')
        self.assertLessEqual(len(url), engine_report.URL_MOST)
        self.assertTrue(cut)

    def test_a_report_changed_by_hand_fits(self):
        url, cut = engine_report.fitted('t', 'x' * 30000, 'r.md')
        self.assertLessEqual(len(url), engine_report.URL_MOST)
        self.assertTrue(cut)
        self.assertIn('r.md', query(url)['body'][0])
        url, cut = engine_report.fitted('t', 'short')
        self.assertFalse(cut)


class TitleAndReason(unittest.TestCase):
    def test_title(self):
        title = engine_report.title_of('Render unavailable: MoonLightIPR exited (0xC0000005).\nmore', 'MoonLightIPR')
        self.assertEqual(title, '[Engine report] MoonLightIPR: MoonLightIPR exited (0xC0000005).')
        self.assertLessEqual(len(engine_report.title_of('x' * 500)), engine_report.TITLE_MOST + len(engine_report.TITLE_PREFIX))
        self.assertEqual(engine_report.title_of(''), '[Engine report] a problem')

    def test_reason_the_failure_first(self):
        panel = SimpleNamespace(_failure='now', _last_failure='before', _fallback_notice='fell back')
        self.assertEqual(engine_report.reason_of(panel), 'now')
        panel._failure = None
        self.assertEqual(engine_report.reason_of(panel), 'before')
        self.assertEqual(engine_report.reason_of(SimpleNamespace(_fallback_notice='fell back')), 'fell back')
        self.assertEqual(engine_report.reason_of(SimpleNamespace()), '')


class Save(unittest.TestCase):
    def test_saved_as_markdown(self):
        with tempfile.TemporaryDirectory() as folder:
            path = engine_report.save('report', folder)
            self.assertTrue(path.name.startswith('engine-report-') and path.suffix == '.md')
            self.assertEqual(path.read_text(encoding='utf-8'), 'report')


class Setup(unittest.TestCase):
    def test_modo_version_as_modo_says_it(self):
        self.assertEqual(engine_report.modo_version(1619), '16.1v9')
        self.assertEqual(engine_report.modo_version('1710'), '17.1v0')
        self.assertEqual(engine_report.modo_version('x'), 'x')

    def test_the_plugins_version_first(self):
        rows = engine_report.setup()
        self.assertEqual(rows[0][0], 'MoonRay for Modo')
        from moonray_modo import __version__
        self.assertIn(__version__, rows[0][1])


class FromTheMoonRayMenu(unittest.TestCase):
    """MoonRay > Report a Problem... (the user, 2026-12-14: "add report a problem to moonray menu tab")."""

    def test_the_menu_and_its_command(self):
        layout = (ROOT / 'kit/MoonRayForModo/layout.cfg').read_text(encoding='utf-8')
        self.assertIn('<list type="Control" val="cmd moonray.reportProblem"><atom type="Label">Report a Problem...</atom>', layout)
        # Beside the Render Log and the Terminal.
        self.assertLess(layout.index('cmd moonray.terminal'), layout.index('cmd moonray.reportProblem'))
        commands = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_commands.py').read_text(encoding='utf-8')
        self.assertIn("lx.bless(ReportProblem,'moonray.reportProblem')", commands)
        self.assertIn('from moonray_modo.engine_report import show_from_menu', commands)

    def test_made_without_the_preview_window(self):
        reason, rows, render_log, terminal_log = engine_report.gather(None)
        self.assertEqual(reason, '')
        self.assertEqual(rows[0][0], 'MoonRay for Modo')
        self.assertEqual(render_log, '')
        self.assertIsInstance(terminal_log, str)


class Wiring(unittest.TestCase):
    def test_the_panel_offers_it(self):
        panel = PANEL.read_text(encoding='utf-8')
        tools = TOOLS.read_text(encoding='utf-8')
        self.assertIn("menu.addAction('Report a Problem...',self.report_problem)", panel)
        self.assertIn('self.report_button.clicked.connect(self.report_problem)', panel)
        self.assertIn("report.setVisible(bool(getattr(self,'_failure',None) or fell))", panel)
        # The reason kept after the next render begins, for a failure and for XPU2's fallback.
        self.assertIn('self._last_failure=self._failure', panel)
        self.assertIn('if self._fallback_notice:self._last_failure=self._fallback_notice', panel)
        self.assertIn('def report_problem(self):', tools)
        self.assertIn('report.clicked.connect(self.report_problem)', tools)


if __name__ == '__main__':
    unittest.main()

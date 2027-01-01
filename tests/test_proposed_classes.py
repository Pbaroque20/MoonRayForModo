# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The kit's own MoonRay classes are named with an asterisk wherever they are mentioned (the user, 2026-12-29: "mentions of
the proposed classes like dwVintageCamera, etc, should be made clear with the asterisk * that they are proposed candidates
for extending MoonRay"): in the documents, each of which says what it means, and in what the kit shows. Items' own names
have none: files are named by them."""
import ast
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo'
sys.path.insert(0, str(KIT / 'python'))

from moonray_modo import entities  # noqa: E402

NAMES = '|'.join(sorted(entities.display(name) for name in entities.PROPOSED))
# Not in a path or a file's name; the star right before it.
UNSTARRED = re.compile(r'(?<![\w/*.\\-])(?:%s)\b(?![/\\]|\.\w)' % NAMES)


def documents():
    git = 'C:/Program Files/Git/cmd/git.exe'
    listed = subprocess.run([git if Path(git).is_file() else 'git', '-C', str(ROOT), 'ls-files', '*.md'], capture_output=True, text=True, check=True)
    return [ROOT / line for line in listed.stdout.splitlines() if (ROOT / line).is_file()]


def said(text):
    """A document's text without its blocks of code, its emphasis and its links' targets."""
    lines, code = [], False
    for line in text.split('\n'):
        if line.lstrip().startswith('```'):
            code = not code
        elif not code:
            lines.append(re.sub(r'\]\([^)]*\)', ']', line))
    return '\n'.join(lines)


class Documents(unittest.TestCase):
    def test_every_mention_has_its_asterisk_and_the_page_says_what_it_means(self):
        named = 0
        for path in documents():
            text = said(path.read_text(encoding='utf-8'))
            # Emphasis about a name is no star: in Markdown the star itself is written \*, in HTML and in code as it is.
            bare = [line.strip()[:120] for line in text.split('\n')
                    if UNSTARRED.search(re.sub(r'(?<!\\)\*{1,2}(?=(?:%s)\b)' % NAMES, '', line) if not re.match(r'\s*<|.*`\*dw', line) else line)]
            self.assertEqual(bare, [], path.name)
            if re.search(r'\*(?:%s)\b' % NAMES, text):
                named += 1
                if path.name != 'DECISIONS_BACKLOG.md':
                    self.assertRegex(text, r'(?i)propos', path.name + ' names them and does not say what the asterisk means')
        self.assertGreaterEqual(named, 5)

    def test_the_front_page_says_so_in_the_users_words(self):
        for name in ('README.md', 'docs/WHATS_NEW_06.md', 'docs/WHATS_NEW_07.md'):
            self.assertIn('\\* Names with an asterisk are proposed candidates for extending MoonRay', (ROOT / name).read_text(encoding='utf-8'))


class Kit(unittest.TestCase):
    def test_titles(self):
        self.assertEqual(entities.titled('OceanPlaneGeometry'), '*dwOcean')
        self.assertEqual(entities.titled('VintageCamera'), '*dwVintageCamera')
        self.assertEqual(entities.titled('RectLight'), 'dwRectLight')
        # An item is made with a name a file can have.
        self.assertFalse(any('*' in entities.display(name) for name in entities.classes()))

    def test_the_forms_and_their_tooltips(self):
        for name in ('entities.cfg', 'preferences.cfg', 'render_settings.cfg'):
            shown = re.findall(r'<atom type="(?:Label|Tooltip)">([^<]*)</atom>', (KIT / name).read_text(encoding='utf-8'))
            self.assertTrue(shown, name)
            self.assertEqual([text[:120] for text in shown if UNSTARRED.search(text)], [], name)
        labels = re.findall(r'<atom type="Label">(\*?(?:%s))</atom>' % NAMES, (KIT / 'entities.cfg').read_text(encoding='utf-8'))
        self.assertEqual(sorted(labels), sorted(2 * [entities.titled(name) for name in entities.PROPOSED]), 'the menu and each tab')

    def test_what_the_kit_says(self):
        bare = []
        for path in sorted((KIT / 'python').rglob('*.py')) + sorted((KIT / 'lxserv').glob('*.py')):
            tree = ast.parse(path.read_text(encoding='utf-8'))
            notes = {id(node.body[0].value) for node in ast.walk(tree) if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef)) and node.body
                     and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)}
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in notes:
                    # (A name alone is an item's.)
                    if UNSTARRED.search(node.value) and not re.fullmatch(NAMES, node.value):
                        bare.append('%s:%d: %s' % (path.name, node.lineno, node.value[:100]))
        self.assertEqual(bare, [])


if __name__ == '__main__':
    unittest.main()

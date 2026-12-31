# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR's Follow drags in the preview's preferences: off unless chosen (a drag is rendered once the mouse is let
go), the panel's live tick asking it, and the session holding a render at the press and taking it up at the release. And
Drag pictures: how large a followed drag's pictures are drawn."""
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
SOURCE = Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python/moonray_modo'

try:
    from moonray_modo import preferences
except ImportError:
    # Without Qt: only what the module names when it is read (as test_moonlightipr_samples does), taken away at once.
    qt = types.ModuleType('PySide2')
    qt.QtCore = types.SimpleNamespace(QSettings=None)
    qt.QtWidgets = types.SimpleNamespace(QDialog=object)
    sys.modules['PySide2'] = qt
    try:
        from moonray_modo import preferences
    finally:
        del sys.modules['PySide2']
        sys.modules.pop('moonray_modo.preferences', None)
        vars(sys.modules['moonray_modo']).pop('preferences', None)


class Store(dict):
    def value(self, key, default=None):
        return self.get(key, default)


def read(stored):
    held = preferences.Preferences.__new__(preferences.Preferences)
    held.store = Store() if stored is None else Store({'moonlightipr/follow_drags': stored})
    return held.get('moonlightipr/follow_drags')


class FollowDrags(unittest.TestCase):
    def test_off_unless_chosen(self):
        self.assertIs(read(None), False)

    def test_chosen_on(self):
        self.assertIs(read('true'), True)
        self.assertIs(read('false'), False)

    def test_in_the_preferences_window(self):
        text = (SOURCE / 'preferences.py').read_text(encoding='utf-8')
        self.assertIn("check('moonlightipr/follow_drags', 'Follow drags'", text)

    def test_the_live_tick_asks_it(self):
        text = (SOURCE / 'panel.py').read_text(encoding='utf-8')
        self.assertIn("if held and ipr and not self._ipr_drags():", text)
        self.assertIn("self.preferences.get('moonlightipr/follow_drags')", text)
        self.assertNotIn('IPR_DRAGS=', text)

    def test_the_session_holds_and_takes_up(self):
        text = (SOURCE / 'moonlightipr_session.py').read_text(encoding='utf-8')
        self.assertIn("self.process.write(b'pause\\n')", text)
        self.assertIn("('continue %d\\n' % held)", text)


ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'


class DragPictures(unittest.TestCase):
    """Whole, or at half their width and height and enlarged as they are denoised (Renderer::setQuarter)."""
    SESSION = (ROOT / 'moonlightipr/session/moonlightipr_session.cpp').read_text(encoding='utf-8')

    def test_the_choice_and_what_the_session_is_told(self):
        from moonray_modo import native
        self.assertEqual(preferences.KEYS['moonlightipr/drag_size'], ('auto', str))
        self.assertEqual([value for _, value in preferences.DRAG_SIZE_CHOICES], ['auto', 'full', 'half'])
        with mock.patch.dict(os.environ):
            os.environ.pop('MOONLIGHTIPR_QUARTER', None)
            for stored, told in (('auto', ''), ('full', '0'), ('half', '1'), ('of another version', '')):
                with mock.patch.object(native, '_setting', lambda name, default=None, stored=stored: stored if name == 'moonlightipr/drag_size' else default):
                    self.assertEqual(native.ipr_drag_size(), told)
            os.environ['MOONLIGHTIPR_QUARTER'] = '0'
            self.assertEqual(native.ipr_drag_size(), '0', 'said in the environment, to compare')
        text = (SOURCE / 'moonlightipr_session.py').read_text(encoding='utf-8')
        self.assertIn("env.insert('MOONLIGHTIPR_QUARTER', self.drag_size)", text)
        self.assertIn('native.ipr_drag_size() != self.drag_size', text, 'a session started with another choice is started again')
        self.assertIn("form.addRow('Drag pictures', combo('moonlightipr/drag_size', DRAG_SIZE_CHOICES,", (SOURCE / 'preferences.py').read_text(encoding='utf-8'))

    def test_one_size_for_a_drag_and_never_its_numbers(self):
        # Chosen at the first step and kept to the release; a picture whose numbers are asked for, or one something is laid over, is drawn whole.
        self.assertIn('if (settings.drag && !lastSettings.drag) dragQuartered = dragSize.quarter(settings.width, settings.height);', self.SESSION)
        self.assertIn('renderer.setQuarter(settings.drag && dragQuartered && showDenoised && drawsItself() && !settings.glow);', self.SESSION)
        send = self.SESSION.index('auto send = [&](')
        self.assertLess(self.SESSION.index('whole();', send), self.SESSION.index('readPicture(settings, ', send))
        self.assertIn('if (!showDenoised) whole();', self.SESSION)

    @unittest.skipUnless(COMPILER.is_file(), 'the toolchain is not here')
    def test_when_a_picture_is_drawn_at_half_its_size(self):
        start = self.SESSION.index('class DragSize {')
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder, 'size.cpp'), Path(folder, 'size.exe')
            source.write_text('#include <algorithm>\n#include <cstdint>\n#include <cstdio>\n#include <cstdlib>\n' +
                              self.SESSION[start:self.SESSION.index('\n};\n', start) + 4] + '''
int main() {
    DragSize size;
    auto say = [&](uint32_t w, uint32_t h) { std::printf("%d", int(size.quarter(w, h))); };
    say(640, 480); say(1024, 576); say(1920, 1080); say(1920, 1600);        // before any drag: a car's
    for (int i = 0; i < 30; ++i) size.took(.016, 1920, 1080, false);        // a scene that takes 16 ms a whole picture
    say(1920, 1080); say(3840, 2160);
    for (int i = 0; i < 30; ++i) size.took(.0315, 1920, 1080, false);       // one that takes a little over a thirtieth of a second,
    say(1920, 1080);
    for (int i = 0; i < 30; ++i) size.took(.028, 1920, 1080, false);        // and then a little under: as the last drag was
    say(1920, 1080);
    for (int i = 0; i < 30; ++i) size.took(.0145, 1920, 1080, true);        // told by its small pictures: 14.5 ms, a whole one about 34
    say(1920, 1080);
    for (int i = 0; i < 30; ++i) size.took(.0105, 1920, 1080, true);        // 10.5 ms: a whole one about 17
    say(1920, 1080);
}
''', encoding='utf-8')
            path = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
            subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-o', str(program), str(source)], check=True, env=path, capture_output=True)
            said = {}
            for chosen in ('', '0', '1'):
                said[chosen] = subprocess.run([str(program)], check=True, env=dict(path, MOONLIGHTIPR_QUARTER=chosen), capture_output=True, text=True).stdout
        self.assertEqual(said, {'': '0011' + '01' + '1' + '1' + '1' + '0', '0': '0' * 10, '1': '1' * 10})


if __name__ == '__main__':
    unittest.main()

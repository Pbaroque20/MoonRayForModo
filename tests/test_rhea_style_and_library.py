"""Two of the user's asks, 2026-12-03:
- Rhea style (Preview Preferences): the vector gradient (default, outlines at full strength) or the radiance cache as it
  is (outlines greying with distance), told to XPU2's session with the outlines in draft.txt ("on vector").
- The docked MoonShine graph editor shows its Node Library by default, at a width to read, not collapsed to nothing.
Source checks; no Modo, no build."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python/moonray_modo'


class RheaStyle(unittest.TestCase):
    def test_preference_and_reader(self):
        prefs = (KIT / 'preferences.py').read_text(encoding='utf-8')
        self.assertIn("'xpu2/rhea_style': ('vector', str),", prefs)
        self.assertIn("RHEA_STYLE_CHOICES = [('Vector gradient', 'vector'), ('Radiance cache', 'vanilla')]", prefs)
        native = (KIT / 'native.py').read_text(encoding='utf-8')
        self.assertIn("return value if value in ('vector', 'vanilla') else 'vector'", native)

    def test_draft_file_carries_the_style(self):
        sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
        try:
            from moonray_modo import persistent, native
        except ImportError:
            self.skipTest('PySide2 not here')
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(native, 'xpu2_rhea_outlines', return_value=False), \
                mock.patch.object(native, 'xpu2_rhea_style', return_value='vanilla'):
            persistent.write_outlines(folder)
            self.assertEqual((Path(folder) / 'draft.txt').read_text(encoding='ascii'), 'off vanilla')

    def test_session_and_lines(self):
        session = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
        self.assertIn('rheaView.objectWarp.op.vector = style == "vector";', session)
        warp = (ROOT / 'rhea/object_warp.h').read_text(encoding='utf-8')
        self.assertIn('if (a > 0 && span > 0 && !op.vector && outDepth[i] > near)', warp)


class NodeLibraryDocked(unittest.TestCase):
    def test_shown_by_default_at_a_width(self):
        editor = (KIT / 'node_editor.py').read_text(encoding='utf-8')
        self.assertIn("library_on=settings.value('dock_node_library',True) in (True,'true','1',1)", editor)
        self.assertIn('splitter.setSizes([180 if library_on else 0,1000,240 if shown else 0])', editor)
        self.assertNotIn('self.show_library.setChecked(False);self.library.setVisible(False)', editor)


if __name__ == '__main__':
    unittest.main()

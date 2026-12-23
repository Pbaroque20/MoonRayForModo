# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Two of the user's asks, 2026-12-03:
- Rhea style (Preview Preferences): the vector gradient (default, outlines at full strength) or the radiance cache as it
  is (no outlines: they come with the vector gradient alone), told to XPU2's session in draft.txt ("on vector", "off vanilla").
- The docked MoonShine graph editor shows its Node Library by default, at a width to read, not collapsed to nothing.
Source checks; no Modo, no build."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python/moonray_modo'


class RheaStyle(unittest.TestCase):
    def test_preference_and_reader(self):
        prefs = (KIT / 'preferences.py').read_text(encoding='utf-8')
        # Hybrid by default since 2026-12-09 (the user): the radiance cache where Rhea knows the view, the vector
        # gradient without outlines where it does not.
        self.assertIn("'xpu2/rhea_style': ('hybrid', str),", prefs)
        self.assertIn("RHEA_STYLE_CHOICES = [('Vector gradient', 'vector'), ('Radiance projection', 'vanilla'), ('Hybrid', 'hybrid')]", prefs)
        native = (KIT / 'native.py').read_text(encoding='utf-8')
        self.assertIn("return value if value in ('vector', 'vanilla', 'hybrid') else 'hybrid'", native)

    def test_draft_file_carries_the_style(self):
        # Read as text: importing persistent needs Qt, and its stand-ins would be left to the rest of the suite.
        source = (KIT / 'persistent.py').read_text(encoding='utf-8')
        self.assertIn("_write_small(root,'draft.txt',('on' if native.xpu2_rhea_outlines() else 'off')+' '+native.xpu2_rhea_style())",
                      source)
        # Written only where it changes: swapped in at every step of a drag XPU2 RT follows, it waited on the session
        # reading it, up to 0.4 s a step (the user's scene, 2026-12-18).
        self.assertIn("if _WRITTEN.get(key) == text and target.is_file():", source)

    def test_session_and_lines(self):
        session = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
        self.assertIn('rheaView.objectWarp.op.vector = style != "vanilla";', session)
        self.assertIn('rheaView.objectWarp.op.hybrid = style == "hybrid";', session)
        warp = (ROOT / 'rhea/object_warp.h').read_text(encoding='utf-8')
        self.assertIn('if (a > 0 && span > 0 && !op.vector && outDepth[i] > near)', warp)
        # The hybrid look: no lines, and each node the store's light as far as the store knows it. None in the look whose
        # cells keep the light alone (Options::light) either.
        self.assertIn('if (op.draft && !op.hybrid && !op.light) findLines(nv, scene, w, h, threads);', warp)
        self.assertIn('if (last && op.draft && !op.hybrid && !op.light && lines.size() == n) {', warp)
        self.assertIn('const float mix = std::max(std::clamp(op.vectorMix, 0.0f, 1.0f), hybridShare(o));', warp)

    def test_hybrid_is_the_cache_where_seen_fading_at_its_border(self):
        # The user, 2026-12-09: "it's not the confidence levels, but just the areas that aren't learned is vector ... the
        # radiance cache would just get blurred/fade into the vector gradient". The store's light wherever it has any; none
        # where it has nothing; eased toward the gradient near what it has not seen, over hybridFade pixels of its object.
        warp = (ROOT / 'rhea/object_warp.h').read_text(encoding='utf-8')
        self.assertIn('static bool hybridSeen(const Node& o) { return o.light ? o.seen : o.kind == 1 && !o.fill && (o.known || o.weight > 0); }',
                      warp)
        self.assertIn('return o.share >= 0 ? o.share : 1.0f;', warp)
        self.assertIn('if (op.hybrid) hybridFadeGrid(g, threads);', warp)
        # Over its own object alone, at about its depth (what a node is told by, 8 bytes in place of 330; no surface: no object).
        self.assertIn('fadeFrom_[k] = {o.kind == 1 ? o.obj : 0u, float(o.w)};', warp)
        self.assertIn('const float near = 0.1f * o.w;', warp)
        self.assertIn('if (c.obj != o.obj || std::fabs(c.w - o.w) > near) continue;', warp)
        self.assertIn('const float u = std::clamp((fadeValue_[k] - 0.5f) / 0.5f, 0.0f, 1.0f);', warp)
        self.assertIn('float hybridFade = 32.0f;', warp)
        self.assertNotIn('hybridLearned', warp)
        session = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
        self.assertIn('XPU2_SESSION_RHEA_HYBRID_FADE', session)


class NodeLibraryDocked(unittest.TestCase):
    def test_shown_by_default_at_a_width(self):
        editor = (KIT / 'node_editor.py').read_text(encoding='utf-8')
        self.assertIn("library_on=settings.value('dock_node_library',True) in (True,'true','1',1)", editor)
        self.assertIn('splitter.setSizes([180 if library_on else 0,1000,240 if shown else 0])', editor)
        self.assertNotIn('self.show_library.setChecked(False);self.library.setVisible(False)', editor)


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A preview window made anew in the same run of Modo opens on the engine last chosen. The user, 2026-12-21:
"switching workspaces resets the engine to moonray, when, for example, moonlightIPR, was selected before": a workspace
switched to makes the window anew, and it opened on Preferences' engine (MoonRay). A new run of Modo still opens on
Preferences' engine, and nothing renders for the engine chosen: realtime is switched on with its button alone."""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PANEL = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')


class EngineKept(unittest.TestCase):
    def test_the_engine_chosen_is_kept_for_the_run(self):
        self.assertIn('CHOSEN_ENGINE = [None]', PANEL)
        changed = PANEL[PANEL.index('    def _engine_changed(self,index):'):]
        changed = changed[:changed.index('\n    def ', 10)]
        self.assertIn('CHOSEN_ENGINE[0]=self.preview_engine.currentData() or CHOSEN_ENGINE[0]', changed)
        # A window being closed does not count as a choice.
        self.assertIn('if not self.disposed:CHOSEN_ENGINE[0]=', changed)

    def test_a_new_window_opens_on_it_else_on_preferences(self):
        self.assertIn("stored=CHOSEN_ENGINE[0] or self.preferences.get('open_engine')", PANEL)

    def test_the_stored_engine_is_set_before_the_list_is_listened_to(self):
        # Set while nothing listens: the list's first entry, added as it is made, is not taken for a choice.
        chosen = PANEL.index("stored=CHOSEN_ENGINE[0] or self.preferences.get('open_engine')")
        listened = PANEL.index('self.preview_engine.currentIndexChanged.connect(self._engine_changed)')
        made = PANEL.index('self.preview_engine=QtWidgets.QComboBox()')
        self.assertLess(made, chosen)
        # The handler is connected in __init__ after the window is built (it runs once by hand for the stored engine).
        self.assertIn('self._engine_changed(0)', PANEL)
        self.assertNotEqual(listened, -1)

    def test_choosing_an_engine_still_switches_nothing_on(self):
        changed = PANEL[PANEL.index('    def _engine_changed(self,index):'):]
        self.assertIn('if self.ipr_mode.isChecked():self.ipr_mode.setChecked(False)', changed[:3000])


if __name__ == '__main__':
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2 RT resolution (Half: realtime XPU2 scenes written with res 2, made full size by OptiX's upscaling model in the
session) and Rhea learns from (SHaRC-style hashing, rhea/DESIGN.md 49 to 51): both off by default, in the preferences
window, told to the session; the session's side present in its source."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
SESSION = ROOT / 'xpu2/interactive'


class Kit(unittest.TestCase):
    def setUp(self):
        self.prefs = (SOURCE / 'preferences.py').read_text(encoding='utf-8')
        self.native = (SOURCE / 'native.py').read_text(encoding='utf-8')

    def test_off_by_default(self):
        self.assertIn("'xpu2/rt_resolution': ('full', str)", self.prefs)
        self.assertIn("'xpu2/rhea_sharc': ('off', str)", self.prefs)

    def test_in_the_preferences_window(self):
        self.assertIn("combo('xpu2/rt_resolution', [('Full', 'full'), ('Half, upscaled by OptiX', 'half')]", self.prefs)
        self.assertIn("combo('xpu2/rhea_sharc'", self.prefs)

    def test_half_writes_res_2_for_realtime_xpu2_only(self):
        render = (SOURCE / 'render.py').read_text(encoding='utf-8')
        self.assertIn("snapshot['_rt_half']=bool(snapshot['_xpu2'] and snapshot.get('_realtime') and not request['output']", render)
        rdla = (SOURCE / 'rdla.py').read_text(encoding='utf-8')
        self.assertIn("""*(['  ["res"] = 2,'] if scene.get('_rt_half') else [])""", rdla)

    def test_the_session_is_told_sharc(self):
        self.assertIn("'XPU2_SESSION_RHEA_SHARC': '0' if xpu2_rhea_sharc() == 'off' else '2'", self.native)
        self.assertIn("'XPU2_SESSION_RHEA_SHARC_TERMINATE': '8' if xpu2_rhea_sharc() == 'end' else '0'", self.native)


class Restart(unittest.TestCase):
    """XPU2 reads its RT engine and what Rhea learns from as it starts: another choice starts the session again. Rhea
    chosen after XPU2 RT once left the session on XPU2's frames while the kit said Rhea (the user, 2026-12-04)."""
    def switches(self, **values):
        import sys
        from unittest import mock
        sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
        from moonray_modo import native
        with mock.patch.multiple(native, **{k: mock.Mock(return_value=v) for k, v in values.items()}):
            return native.source_switches()

    def test_engine_change_restarts(self):
        self.assertNotEqual(self.switches(xpu2_rt_engine='rhea'), self.switches(xpu2_rt_engine='xpu2'))

    def test_sharc_change_restarts(self):
        self.assertNotEqual(self.switches(xpu2_rhea_sharc='off'), self.switches(xpu2_rhea_sharc='end'))

    def test_nrc_change_restarts(self):
        self.assertNotEqual(self.switches(xpu2_rhea_nrc=False), self.switches(xpu2_rhea_nrc=True))

    def test_progressive_change_restarts_and_is_told(self):
        self.assertNotEqual(self.switches(xpu2_rhea_progressive='whole'), self.switches(xpu2_rhea_progressive='progressive'))
        native = (SOURCE / 'native.py').read_text(encoding='utf-8')
        self.assertIn("'XPU2_SESSION_RHEA_WHOLE': '1' if xpu2_rhea_progressive() == 'whole' else '0'", native)
        self.assertIn("'xpu2/rhea_progressive': ('whole', str)", (SOURCE / 'preferences.py').read_text(encoding='utf-8'))


class NeuralCache(unittest.TestCase):
    """Rhea's neural radiance cache (rhea/DESIGN.md 54): off by default, told to XPU2, its DLL's interface and the
    session's loader in the repository."""
    def test_off_by_default_and_told(self):
        prefs = (SOURCE / 'preferences.py').read_text(encoding='utf-8')
        self.assertIn("'xpu2/rhea_nrc': (False, bool)", prefs)
        self.assertIn("check('xpu2/rhea_nrc', 'Rhea neural cache'", prefs)
        native = (SOURCE / 'native.py').read_text(encoding='utf-8')
        self.assertIn("'XPU2_SESSION_RHEA_NRC': '1' if xpu2_rhea_nrc() else '0'", native)

    def test_interface_and_loader(self):
        nrc = ROOT / 'rhea/nrc'
        header = (nrc / 'rhea_nrc.h').read_text(encoding='utf-8')
        client = (nrc / 'rhea_nrc_client.h').read_text(encoding='utf-8')
        for name in ('rhea_nrc_version', 'rhea_nrc_create', 'rhea_nrc_train', 'rhea_nrc_infer', 'rhea_nrc_reset'):
            self.assertIn(name, header)
            self.assertIn('"%s"' % name, client)
        self.assertIn('#define RHEA_NRC_INPUTS 14', header)
        if (SESSION / 'rhea_nrc_samples.h').is_file():
            self.assertIn('constexpr int Inputs = 14;', (SESSION / 'rhea_nrc_samples.h').read_text(encoding='utf-8'))


class Session(unittest.TestCase):
    def test_shown_size_and_upscaling(self):
        if not (SESSION / 'xpu2_session.cc').is_file():
            self.skipTest('XPU2 sources not here')
        scene = (SESSION / 'cpu_scene.h').read_text(encoding='utf-8')
        self.assertIn('unsigned shownWidth=0,shownHeight=0;', scene)
        session = (SESSION / 'xpu2_session.cc').read_text(encoding='utf-8')
        self.assertIn('shared.enlarge(width, height, scene.plan->shownWidth, scene.plan->shownHeight);', session)
        self.assertIn('if (gaps || rheaDenoiseNow || scene.plan->shownWidth) {', session)


if __name__ == '__main__':
    unittest.main()

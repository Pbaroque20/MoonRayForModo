# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Smart Render and Safe Denoising do not apply to MoonRay LS, nor to RT with MoonRay on the standard XPU (the user,
2026-12-21: "smart render/safe denoise should not apply to RT XPU moonray and moonray LS"): the renderer leaves them out,
the picture's menu greys them, saying why, and its foot does not name them. And the menu's Safe Denoising is On or Off,
denoising with Render Settings' Denoiser ("safe denoising, right click menu shoudl be either on/off, because the denoiser
method would be driven by render settings"). No Modo."""
import pathlib
import sys
import textwrap
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PY = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
sys.path.insert(0, str(PY.parent))
PANEL = (PY / 'panel.py').read_text(encoding='utf-8')
RENDER = (PY / 'render.py').read_text(encoding='utf-8')


def method(name):
    """A method of the panel as a plain function, from its source, for a stand-in panel."""
    start = PANEL.index('    def %s(self' % name)
    end = PANEL.index('\n    def ', start + 10)
    # In the kit's package, for its imports of the kit's modules (from .denoising ...).
    space = {'__package__': 'moonray_modo', '__name__': 'moonray_modo.panel_methods'}
    exec(textwrap.dedent(PANEL[start:end]), space)
    return space[name]


def panel(engine='moonray', low=False, following=False, rt=False, xpu2=False):
    held = types.SimpleNamespace(_following=following, ipr_mode=types.SimpleNamespace(isChecked=lambda: rt))
    held._engine = lambda: 'moonlightipr' if engine == 'moonlightipr' else 'moonray'
    held._low = lambda: low
    held._xpu2_previews = lambda: xpu2
    return held


class Away(unittest.TestCase):
    away = staticmethod(method('_denoise_switches_away'))

    def test_moonray_ls_and_rt_on_xpu_leave_them_out(self):
        self.assertEqual(self.away(panel(low=True)), 'MoonRay LS')
        self.assertEqual(self.away(panel(rt=True)), 'RT with MoonRay XPU')
        self.assertEqual(self.away(panel(following=True)), 'RT with MoonRay XPU')

    def test_a_moonray_render_and_xpu2_are_as_they_were(self):
        self.assertIsNone(self.away(panel()))
        self.assertIsNone(self.away(panel(rt=True, xpu2=True)))
        self.assertIsNone(self.away(panel(engine='moonlightipr', rt=True)))


class Renderer(unittest.TestCase):
    def test_smart_render_does_not_watch_a_realtime_render(self):
        watch = RENDER[RENDER.index("level=denoising.settings(self.active['snapshot'].get('denoising',{}))['smart']"):]
        watch = watch[:watch.index('from .smart_render import Watch')]
        self.assertIn("not self.active['snapshot'].get('_ipr')", watch)
        self.assertIn("not self.active['snapshot'].get('_realtime')", watch)

    def test_safe_denoising_does_not_save_a_realtime_xpu_render(self):
        self.assertIn("xpu_rt=bool(snapshot.get('_realtime')) and not snapshot.get('_xpu2')", RENDER)
        self.assertIn("['safe'] and not snapshot.get('_ipr') and not xpu_rt and not snapshot.get('_recovery')", RENDER)
        # _xpu2 is known by then.
        self.assertLess(RENDER.index("snapshot['_xpu2']=bool("), RENDER.index('xpu_rt=bool('))


class Panel(unittest.TestCase):
    def test_the_menus_grey_them_saying_why(self):
        self.assertIn("if away:smart.setEnabled(False);smart.setToolTip('Smart Render does not apply to %s.'%away)", PANEL)
        self.assertIn("if away:safe.setEnabled(False);safe.setToolTip('Safe Denoising does not apply to %s.'%away)", PANEL)

    def test_smart_render_is_not_on_for_them(self):
        smart = PANEL[PANEL.index('    def _smart_on(self):'):]
        self.assertIn('if self._denoise_switches_away():return False', smart[:1200])

    def test_the_foot_of_the_picture_does_not_name_them(self):
        words = PANEL[PANEL.index('    def _hud_words(self):'):]
        words = words[:words.index('\n    def ', 10)]
        self.assertIn('away=self._denoise_switches_away()', words)
        self.assertIn("and not xpu2 and not away:\n                words.append('Safe Denoiser')", words)
        self.assertEqual(words.count('not xpu2 and not away'), 3)

    def test_safe_denoising_is_on_or_off(self):
        menu = PANEL[PANEL.index("safe=QtWidgets.QMenu('Safe Denoising',menu)"):]
        menu = menu[:menu.index('menu.addMenu(safe)')]
        self.assertIn("(('Off',False,", menu)
        self.assertIn("('On',True,", menu)
        self.assertNotIn("('OptiX','optix'", menu)
        self.assertNotIn("('Open Image Denoise','oidn_cpu'", menu)
        # With Render Settings' Denoiser Off, On is greyed.
        self.assertIn('if value and not named:action.setEnabled(False)', menu)

    def test_switching_it_leaves_render_settings_denoiser_alone(self):
        chosen = method('_safe_chosen')
        stored = {}
        held = types.SimpleNamespace(status=types.SimpleNamespace(setText=lambda text: stored.setdefault('said', []).append(text)))
        held._hud_update = lambda: None
        held._store = lambda **changes: stored.update(changes) or True
        space = chosen.__globals__
        space['DENOISER_NAMES'] = {'optix': 'OptiX', 'oidn_cpu': 'Open Image Denoise'}
        for denoiser in ('optix', 'oidn_cpu'):
            stored.clear()
            held._settings_values = lambda d=denoiser: {'denoising': {'engine': d, 'safe': False, 'smart': 'off'}}
            chosen(held, True)
            self.assertEqual(stored['denoising']['engine'], denoiser)
            self.assertIs(stored['denoising']['safe'], True)
            chosen(held, False)
            self.assertIs(stored['denoising']['safe'], False)
            self.assertEqual(stored['denoising']['engine'], denoiser)
        # With the Denoiser Off: nothing written, and the status says to choose one.
        stored.clear()
        held._settings_values = lambda: {'denoising': {'engine': 'off', 'safe': False, 'smart': 'off'}}
        chosen(held, True)
        self.assertNotIn('denoising', stored)
        self.assertIn('Choose a Denoiser in Render Settings', stored['said'][-1])
        # The names the menu once offered still switch it on or off (tools/probe_modes.py).
        held._settings_values = lambda: {'denoising': {'engine': 'optix', 'safe': False, 'smart': 'off'}}
        chosen(held, 'optix')
        self.assertIs(stored['denoising']['safe'], True)
        chosen(held, 'off')
        self.assertIs(stored['denoising']['safe'], False)


if __name__ == '__main__':
    unittest.main()
